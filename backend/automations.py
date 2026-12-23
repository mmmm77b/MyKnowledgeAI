"""自动化（定时研究）：一条 query 每隔 interval_minutes 跑一次 RAG 问答，结果存 last_result。

用法（API）：POST /automations {query, interval_minutes} → 列表/删除/立即跑。
后台：automations.start() 在事件循环里起一个 loop（跟 scheduler 一样 asyncio 版）。
"""

import asyncio
import time
from datetime import datetime, timedelta, timezone

from backend.database import get_connection

POLL_SECONDS = 60
MAX_RUNS_PER_AUTOMATION = 100
_task = None


def _now():
    return datetime.now(timezone.utc)


def _parse_ts(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def list_automations(user_id=None, limit=0, offset=0):
    """列自动化；limit=0 表示全部。"""
    conn = get_connection()
    try:
        sql = "SELECT * FROM automations"
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        sql += " ORDER BY id DESC"
        if limit > 0:
            sql += " LIMIT ? OFFSET ?"
            args.extend([limit, offset])
        rows = conn.execute(sql, args).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            last = conn.execute(
                "SELECT status, error, created_at FROM automation_runs "
                "WHERE automation_id = ? ORDER BY id DESC LIMIT 1",
                (item["id"],),
            ).fetchone()
            item["last_run_status"] = last["status"] if last else ""
            item["last_run_error"] = (last["error"] or "") if last else ""
            item["last_run_created_at"] = last["created_at"] if last else ""
            items.append(item)
        return items
    finally:
        conn.close()


def get_automation(aid):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM automations WHERE id = ?", (aid,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_automation(user_id, query, interval_minutes=1440, kind="qa", hours=24,
                      save_to_kb=0):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO automations (user_id, query, interval_minutes, kind, hours, save_to_kb) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, query, interval_minutes, kind, hours, 1 if save_to_kb else 0),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def update_automation(aid, user_id=None, **fields):
    """部分更新自动化任务（enabled/interval_minutes/query/hours/save_to_kb/kind）。

    返回更新后的行；不存在或不属于该用户返回 None。
    """
    allowed = ("enabled", "interval_minutes", "query", "hours", "save_to_kb", "kind")
    sets = []
    args = []
    for key in allowed:
        if key not in fields or fields[key] is None:
            continue
        value = fields[key]
        if key in ("enabled", "save_to_kb"):
            value = 1 if value else 0
        sets.append(f"{key} = ?")
        args.append(value)
    if not sets:
        row = get_automation(aid)
        if row is None or (user_id is not None and row.get("user_id") != user_id):
            return None
        return row
    conn = get_connection()
    try:
        sql = "UPDATE automations SET " + ", ".join(sets) + " WHERE id = ?"
        args.append(aid)
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        cur = conn.execute(sql, args)
        conn.commit()
        if cur.rowcount <= 0:
            return None
    finally:
        conn.close()
    return get_automation(aid)


def delete_automation(aid, user_id=None):
    """删除自动化任务；同时清理它的执行历史，避免留下孤儿记录。"""
    conn = get_connection()
    try:
        if user_id is None:
            cur = conn.execute("DELETE FROM automations WHERE id = ?", (aid,))
        else:
            cur = conn.execute(
                "DELETE FROM automations WHERE id = ? AND user_id = ?", (aid, user_id)
            )
        deleted = cur.rowcount > 0
        if deleted:
            conn.execute("DELETE FROM automation_runs WHERE automation_id = ?", (aid,))
        conn.commit()
        return deleted
    finally:
        conn.close()


def _record_run(automation_id, user_id, kind, status, result, error, elapsed_ms):
    """写一条自动化执行历史，返回 run_id；每个任务只保留最近 100 条。"""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO automation_runs "
            "(automation_id, user_id, kind, status, result, error, elapsed_ms) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (automation_id, user_id or 0, kind or "qa", status or "ok",
             (result or "")[:20000], error or "", elapsed_ms),
        )
        conn.execute(
            "DELETE FROM automation_runs WHERE automation_id = ? AND id NOT IN ("
            "SELECT id FROM automation_runs WHERE automation_id = ? "
            "ORDER BY id DESC LIMIT ?)",
            (automation_id, automation_id, MAX_RUNS_PER_AUTOMATION),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_runs(automation_id=None, user_id=None, limit=20):
    """列自动化执行历史（新的在前）；limit=0 表示全部。"""
    conn = get_connection()
    try:
        sql = "SELECT * FROM automation_runs"
        where = []
        args = []
        if automation_id is not None:
            where.append("automation_id = ?")
            args.append(automation_id)
        if user_id is not None:
            where.append("user_id = ?")
            args.append(user_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC"
        if limit and limit > 0:
            sql += " LIMIT ?"
            args.append(limit)
        rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def run_stats(user_id=None, automation_id=None):
    """执行历史统计：总数/成功/失败/失败率与最近一次失败摘要（按用户隔离）。"""
    conn = get_connection()
    try:
        where = []
        args = []
        if automation_id is not None:
            where.append("automation_id = ?")
            args.append(automation_id)
        if user_id is not None:
            where.append("user_id = ?")
            args.append(user_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        row = conn.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END), 0) AS ok, "
            "COALESCE(SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END), 0) AS errors "
            "FROM automation_runs" + clause,
            args,
        ).fetchone()
        total = int(row["total"] or 0) if row else 0
        ok = int(row["ok"] or 0) if row else 0
        errors = int(row["errors"] or 0) if row else 0
        last = conn.execute(
            "SELECT error, created_at FROM automation_runs"
            + clause + (" AND " if clause else " WHERE ")
            + "status = 'error' ORDER BY id DESC LIMIT 1",
            args,
        ).fetchone()
        return {
            "total": total,
            "ok": ok,
            "error": errors,
            "error_rate": round(errors / total, 4) if total else 0.0,
            "last_error": (last["error"] or "") if last else "",
            "last_error_at": last["created_at"] if last else "",
        }
    finally:
        conn.close()


def _run_briefing(row):
    """跑一次行业简报：生成简报（可选保存到知识库）→ 通知。"""
    from backend import briefing
    hours = int(row.get("hours") or 24)
    result = briefing.generate_briefing(hours=hours, use_llm=True)
    answer = result.get("markdown") or ""
    saved = None
    if row.get("save_to_kb"):
        saved = briefing.save_briefing_result(row["user_id"], result)

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE automations SET last_run_at = ?, last_result = ? WHERE id = ?",
            (_now().isoformat(), answer, row["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    text = (f"🤖 定时行业简报（近 {hours} 小时）：{result.get('headline') or ''}\n"
            f"{(result.get('overview') or '')[:200]}")
    if saved:
        if saved.get("duplicate"):
            text += "\n知识库已有同名简报，已跳过保存"
        else:
            text += f"\n已保存到知识库（文档 #{saved.get('document_id')}）"
    from backend import notifications
    notifications.add(row["user_id"], text)

    _maybe_webhook(text)
    out = {"id": row["id"], "kind": "briefing", "query": row.get("query") or "",
           "answer": answer, "headline": result.get("headline") or "",
           "overview": result.get("overview") or ""}
    if saved:
        out["saved"] = saved
    return out


def _run_qa(row):
    """跑一次 RAG 问答定时研究。"""
    from backend.rag_sevice import answer_question

    result = answer_question(question=row["query"], top_k=3, think=False,
                             user_id=row["user_id"])
    answer = result.get("answer") or ""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE automations SET last_run_at = ?, last_result = ? WHERE id = ?",
            (_now().isoformat(), answer, row["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    text = f"🤖 定时研究有结果了：{row['query']}\n{answer[:200]}"
    from backend import notifications
    notifications.add(row["user_id"], text)

    _maybe_webhook(text)
    return {"id": row["id"], "kind": "qa", "query": row["query"], "answer": answer}


def _run_agent(row):
    """跑一次定时 Agent 任务：让 Agent 自主调用工具完成 query → 存结果并发通知。"""
    from backend import agent, notifications

    result = agent.run_agent(
        row["query"], max_steps=3, user_id=row["user_id"], role="auto"
    )
    answer = result.get("answer") or ""
    status = result.get("status") or "ok"
    if status == "pending_approval":
        raise RuntimeError("Agent 需要人工审批才能继续，请在 Agent 页处理")
    if status != "ok":
        raise RuntimeError(result.get("error") or f"Agent 执行失败（{status}）")

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE automations SET last_run_at = ?, last_result = ? WHERE id = ?",
            (_now().isoformat(), answer, row["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    text = f"🤖 定时 Agent 任务完成：{row['query']}\n{answer[:200]}"
    notifications.add(row["user_id"], text)
    _maybe_webhook(text)
    return {
        "id": row["id"], "kind": "agent", "query": row["query"], "answer": answer,
        "status": status, "steps": len(result.get("steps") or []),
    }


def _notify_failure(row, kind, exc):
    """失败时写一条站内通知（通知写入失败不影响原始异常继续抛出）。"""
    try:
        from backend import notifications
        labels = {"briefing": "定时行业简报", "agent": "定时 Agent 任务"}
        label = labels.get(kind, "定时研究")
        query = (row.get("query") or "").strip()
        head = query[:80] if query else (kind or "任务")
        error_text = f"{type(exc).__name__}: {exc}"
        text = f"⚠️ {label}执行失败：{head}\n{error_text[:200]}"
        notifications.add(row.get("user_id", 0), text)
    except Exception as notify_exc:
        print(f"[automations] 失败通知写入失败（忽略）：{type(notify_exc).__name__}: {notify_exc}")


def run_automation(aid):
    """立刻跑一次：按 kind 跑 RAG 问答、行业简报或 Agent 任务 → 存 last_result → 插通知 → 记执行历史。"""
    row = get_automation(aid)
    if row is None:
        return None
    kind = row.get("kind") or "qa"
    started = time.perf_counter()
    try:
        if kind == "briefing":
            out = _run_briefing(row)
        elif kind == "agent":
            out = _run_agent(row)
        else:
            out = _run_qa(row)
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        _record_run(aid, row.get("user_id"), kind, "error", "",
                    f"{type(exc).__name__}: {exc}", elapsed_ms)
        _notify_failure(row, kind, exc)
        raise
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    _record_run(aid, row.get("user_id"), kind, "ok", out.get("answer") or "",
                "", elapsed_ms)
    out["elapsed_ms"] = elapsed_ms
    return out


def _maybe_webhook(text):
    """可选：设了 MKAI_WEBHOOK_URL 就 POST 一条 JSON（失败不影响）。"""
    import os
    url = (os.environ.get("MKAI_WEBHOOK_URL") or "").strip()
    if not url:
        return
    try:
        import requests
        requests.post(url, json={"text": text}, timeout=5)
    except Exception as exc:
        print(f"[automations] webhook 失败：{exc}")


def is_due(row, now=None):
    """enabled 且（没跑过 或 到了 next 时间）→ 该跑了。"""
    if not row.get("enabled"):
        return False
    last = _parse_ts(row.get("last_run_at"))
    if last is None:
        return True
    interval = row.get("interval_minutes") or 1440
    return (now or _now()) >= last + timedelta(minutes=interval)


def run_due():
    """扫一遍所有 automation，到点的跑一次。返回跑了的条数。"""
    ran = 0
    try:
        rows = list_automations()
    except Exception:
        return 0
    for row in rows:
        if not is_due(row):
            continue
        try:
            run_automation(row["id"])
            ran += 1
        except Exception as exc:
            print(f"[automations] {row['id']} 失败：{exc}")
    return ran


async def _loop():
    while True:
        try:
            await asyncio.to_thread(run_due)
        except Exception as exc:
            print(f"[automations] 循环出错：{type(exc).__name__}: {exc}")
        try:
            from backend import learning
            await asyncio.to_thread(learning.notify_due_reminders)
        except Exception as exc:
            print(f"[automations] 学习提醒出错：{type(exc).__name__}: {exc}")
        try:
            from backend import db_backup
            await asyncio.to_thread(db_backup.auto_backup_if_due)
        except Exception as exc:
            print(f"[automations] 自动备份出错：{type(exc).__name__}: {exc}")
        await asyncio.sleep(POLL_SECONDS)


def start():
    global _task
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())
    print(f"[automations] 已启动，检查间隔 {POLL_SECONDS}s")


def stop():
    global _task
    if _task and not _task.done():
        _task.cancel()
    _task = None
