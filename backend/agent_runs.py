"""Agent 运行记录：每次 run_agent 的结果、步骤轨迹、状态与耗时落库。

用途：刷新页面后仍能回看历史执行过程，为后续 Agent 评估（完成率/耗时）
提供数据基础。按 user_id 隔离。
"""

import json

from backend.database import get_connection


def record_run(user_id, question, answer, steps=None, status="ok",
               error="", max_steps=5, elapsed_ms=None, role="general"):
    """写入一条 Agent 运行记录，返回 run_id。"""
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO agent_runs
               (user_id, question, answer, steps, status, error, max_steps, elapsed_ms, agent_role)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, question, answer or "",
             json.dumps(steps or [], ensure_ascii=False),
             status or "ok", error or "", max_steps, elapsed_ms, role or "general"),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_runs(user_id=None, limit=20, offset=0):
    """列出运行记录（不含完整步骤），新的在前。limit=0 表示全部。"""
    conn = get_connection()
    try:
        sql = """SELECT id, user_id, question, answer, steps, status, error,
                        max_steps, elapsed_ms, agent_role, created_at
                 FROM agent_runs"""
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        sql += " ORDER BY id DESC"
        if limit > 0:
            sql += " LIMIT ? OFFSET ?"
            args.extend([limit, offset])
        rows = conn.execute(sql, args).fetchall()
        total_sql = "SELECT COUNT(*) c FROM agent_runs"
        total_args = []
        if user_id is not None:
            total_sql += " WHERE user_id = ?"
            total_args.append(user_id)
        total = conn.execute(total_sql, total_args).fetchone()["c"]
    finally:
        conn.close()
    runs = []
    for row in rows:
        d = dict(row)
        d["step_count"] = _step_count(d)
        d.pop("steps", None)
        runs.append(d)
    return runs, total


def _step_count(run):
    """列表里的步骤数：存了 steps JSON，解析失败返回 0。"""
    return len(_parse_steps(run.get("steps")))


def _parse_steps(raw):
    if isinstance(raw, list):
        return raw
    try:
        value = json.loads(raw or "[]")
        return value if isinstance(value, list) else []
    except Exception:
        return []


def get_run(run_id, user_id=None):
    """取一条运行记录（含解析后的 steps）；不存在/不属于该用户返回 None。"""
    conn = get_connection()
    try:
        sql = """SELECT id, user_id, question, answer, steps, status, error,
                        max_steps, elapsed_ms, agent_role, created_at
                 FROM agent_runs WHERE id = ?"""
        args = [run_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        row = conn.execute(sql, args).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    d = dict(row)
    d["steps"] = _parse_steps(d.get("steps"))
    return d


def stats(user_id=None):
    """Agent 评估统计：完成率、平均耗时、平均步骤数。按用户隔离。"""
    conn = get_connection()
    try:
        sql = "SELECT status, elapsed_ms, steps FROM agent_runs"
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    total = len(rows)
    ok = sum(1 for r in rows if (r["status"] or "ok") == "ok")
    elapsed = [r["elapsed_ms"] for r in rows if r["elapsed_ms"] is not None]
    steps = [len(_parse_steps(r["steps"])) for r in rows]
    return {
        "total": total,
        "ok": ok,
        "failed": total - ok,
        "success_rate": round(ok / total, 4) if total else 0.0,
        "avg_elapsed_ms": round(sum(elapsed) / len(elapsed)) if elapsed else None,
        "avg_steps": round(sum(steps) / len(steps), 2) if steps else None,
    }
