"""Agent 工具权限确认：挂起待确认的工具调用与恢复检查点。"""

import json
from datetime import datetime

from backend.database import get_connection


def create_approval(user_id, tool, args, state, preview=""):
    """保存一条待确认记录（含人类可读预览），返回 approval_id。"""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO agent_approvals (user_id, tool, args, state, preview) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, tool, json.dumps(args or {}, ensure_ascii=False),
             json.dumps(state or {}, ensure_ascii=False), preview or ""),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_approval(approval_id, user_id=None):
    """读取一条确认记录（含解析后的 args/state 与 preview）；不存在返回 None。"""
    conn = get_connection()
    try:
        sql = ("SELECT id, user_id, tool, args, state, preview, status, created_at, decided_at "
               "FROM agent_approvals WHERE id = ?")
        params = [approval_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        row = conn.execute(sql, params).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    item = dict(row)
    item["preview"] = item.get("preview") or ""
    try:
        item["args"] = json.loads(item["args"] or "{}")
    except Exception:
        item["args"] = {}
    try:
        item["state"] = json.loads(item["state"] or "{}")
    except Exception:
        item["state"] = {}
    return item


def decide_approval(approval_id, status):
    """把 pending 记录置为 approved/rejected；已处理过返回 False。"""
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE agent_approvals SET status = ?, decided_at = ? "
            "WHERE id = ? AND status = 'pending'",
            (status, datetime.now().isoformat(timespec="seconds"), approval_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
