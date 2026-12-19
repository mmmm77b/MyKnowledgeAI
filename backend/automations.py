"""自动化（定时研究）：一条 query 每隔 interval_minutes 跑一次 RAG 问答，结果存 last_result。

用法（API）：POST /automations {query, interval_minutes} → 列表/删除/立即跑。
后台：automations.start() 在事件循环里起一个 loop（跟 scheduler 一样 asyncio 版）。
"""

import asyncio
from datetime import datetime, timedelta, timezone

from backend.database import get_connection

POLL_SECONDS = 60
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
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_automation(aid):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM automations WHERE id = ?", (aid,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_automation(user_id, query, interval_minutes=1440):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO automations (user_id, query, interval_minutes) VALUES (?, ?, ?)",
            (user_id, query, interval_minutes),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def delete_automation(aid, user_id=None):
    conn = get_connection()
    try:
        if user_id is None:
            cur = conn.execute("DELETE FROM automations WHERE id = ?", (aid,))
        else:
            cur = conn.execute(
                "DELETE FROM automations WHERE id = ? AND user_id = ?", (aid, user_id)
            )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def run_automation(aid):
    """立刻跑一次：answer_question(query) → 存 last_result / last_run_at → 插通知。"""
    row = get_automation(aid)
    if row is None:
        return None
    from backend.rag_sevice import answer_question

    result = answer_question(question=row["query"], top_k=3, think=False,
                             user_id=row["user_id"])
    answer = result.get("answer") or ""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE automations SET last_run_at = ?, last_result = ? WHERE id = ?",
            (_now().isoformat(), answer, aid),
        )
        conn.commit()
    finally:
        conn.close()

    text = f"🤖 定时研究有结果了：{row['query']}\n{answer[:200]}"
    from backend import notifications
    notifications.add(row["user_id"], text)

    _maybe_webhook(text)
    return {"id": aid, "query": row["query"], "answer": answer}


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
