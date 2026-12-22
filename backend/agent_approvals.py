"""Agent 工具权限确认：挂起待确认的工具调用、恢复检查点与审批记录管理。"""

import json
from datetime import datetime, timedelta, timezone

from backend.database import get_connection

APPROVAL_STATUSES = ("pending", "approved", "rejected", "expired")


def create_approval(user_id, tool, args, state, preview="", session_id=None):
    """保存一条待确认记录（含人类可读预览与会话关联），返回 approval_id。"""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO agent_approvals "
            "(user_id, tool, args, state, preview, session_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, tool, json.dumps(args or {}, ensure_ascii=False),
             json.dumps(state or {}, ensure_ascii=False), preview or "",
             int(session_id or 0)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_approval(approval_id, user_id=None):
    """读取一条确认记录（含解析后的 args/state 与 preview）；不存在返回 None。"""
    conn = get_connection()
    try:
        sql = ("SELECT id, user_id, tool, args, state, preview, session_id, status, "
               "created_at, decided_at FROM agent_approvals WHERE id = ?")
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
    item["session_id"] = item.get("session_id") or 0
    try:
        item["args"] = json.loads(item["args"] or "{}")
    except Exception:
        item["args"] = {}
    try:
        item["state"] = json.loads(item["state"] or "{}")
    except Exception:
        item["state"] = {}
    return item


def list_approvals(user_id=None, status=None, limit=20, offset=0):
    """列审批记录（新的在前，不含内部检查点 state）；返回 (items, total)。"""
    where = []
    args = []
    if user_id is not None:
        where.append("user_id = ?")
        args.append(user_id)
    if status:
        where.append("status = ?")
        args.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    conn = get_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) c FROM agent_approvals" + clause, args
        ).fetchone()["c"]
        sql = ("SELECT id, user_id, tool, args, preview, session_id, status, "
               "created_at, decided_at FROM agent_approvals" + clause +
               " ORDER BY id DESC LIMIT ? OFFSET ?")
        rows = conn.execute(sql, [*args, limit, offset]).fetchall()
    finally:
        conn.close()
    items = []
    for row in rows:
        item = dict(row)
        item["preview"] = item.get("preview") or ""
        item["session_id"] = item.get("session_id") or 0
        try:
            item["args"] = json.loads(item["args"] or "{}")
        except Exception:
            item["args"] = {}
        items.append(item)
    return items, total


def cleanup_approvals(keep_days=7, user_id=None):
    """清理过期审批记录，返回 {"expired": 过期挂起数, "deleted": 删除已处理数}。

    - pending 且创建超过 keep_days 天 → 标记为 expired（不能再批准/拒绝）；
    - 已处理（approved/rejected/expired）且 decided_at 超过 keep_days 天 → 删除。
    时间比较：created_at 是 SQLite CURRENT_TIMESTAMP（UTC），decided_at 是本地 ISO 时间。
    """
    now_local = datetime.now()
    cutoff_utc = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime(
        "%Y-%m-%d %H:%M:%S")
    cutoff_local = (now_local - timedelta(days=keep_days)).isoformat(timespec="seconds")
    now_local_text = now_local.isoformat(timespec="seconds")

    user_clause = " AND user_id = ?" if user_id is not None else ""
    user_args = [user_id] if user_id is not None else []
    conn = get_connection()
    try:
        expired = conn.execute(
            "UPDATE agent_approvals SET status = 'expired', decided_at = ? "
            "WHERE status = 'pending' AND created_at < ?" + user_clause,
            [now_local_text, cutoff_utc, *user_args],
        ).rowcount
        deleted = conn.execute(
            "DELETE FROM agent_approvals WHERE status != 'pending' "
            "AND decided_at IS NOT NULL AND decided_at < ?" + user_clause,
            [cutoff_local, *user_args],
        ).rowcount
        conn.commit()
    finally:
        conn.close()
    return {"expired": expired, "deleted": deleted}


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
