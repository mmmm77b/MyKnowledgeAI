"""会话记忆（多轮对话）：sessions / messages 两张表的读写。

设计（简单能跑 + 预留升级）：
- 每个 session 存一串 role/content 消息。
- 历史注入用「最近 N 条」裁剪，防止 context window 爆掉。
- 预留：以后要把长期记忆换成向量检索、摘要压缩，只改 get_history 这里。

注意：messages 表的外键 CASCADE 在 SQLite 默认不生效（同 chunks 的坑），
所以 delete_session 里要手动先删 messages。
"""

from backend.database import get_connection

# 最多带多少轮历史进 prompt（太多会挤占资料空间）
MAX_HISTORY = 10


def create_session(title=None, user_id=0):
    conn = get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO sessions (title, user_id) VALUES (?, ?)", (title, user_id)
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def add_message(session_id, role, content, sources=None):
    """role: 'user' 或 'assistant'。sources（可选）= 参考片段列表，存 JSON。"""
    import json as _json
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO messages (session_id, role, content, sources) VALUES (?, ?, ?, ?)",
            (session_id, role, content,
             _json.dumps(sources, ensure_ascii=False) if sources else None),
        )
        conn.commit()
    finally:
        conn.close()


def get_history(session_id, limit=MAX_HISTORY):
    """返回最近 limit 条消息，按时间正序（旧的在前）。sources 解析成 list。"""
    import json as _json
    if not session_id:
        return []
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT role, content, sources FROM (
                SELECT role, content, sources, id FROM messages
                WHERE session_id = ?
                ORDER BY id DESC LIMIT ?
            ) ORDER BY id ASC
            """,
            (session_id, limit),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        sources = None
        try:
            sources = _json.loads(row["sources"]) if row["sources"] else None
        except Exception:
            sources = None
        out.append({"role": row["role"], "content": row["content"], "sources": sources})
    return out


def list_sessions(user_id=None, limit=50, offset=0):
    """user_id=None 列全部（单机/兼容）；给了就只列这个用户的。limit=0 表示全部。"""
    conn = get_connection()
    try:
        sql = """
            SELECT s.id, s.title, s.created_at,
                   (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS n
            FROM sessions s
            {where}
            ORDER BY s.id DESC
        """
        args = []
        if user_id is not None:
            sql = sql.format(where="WHERE s.user_id = ?")
            args.append(user_id)
        else:
            sql = sql.format(where="")
        if limit > 0:
            sql += " LIMIT ? OFFSET ?"
            args.extend([limit, offset])
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def count_sessions(user_id=None):
    """会话总数（分页 total 用）。"""
    conn = get_connection()
    try:
        if user_id is None:
            row = conn.execute("SELECT COUNT(*) c FROM sessions").fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) c FROM sessions WHERE user_id = ?", (user_id,)
            ).fetchone()
        return row["c"] if row else 0
    finally:
        conn.close()


def get_session(session_id):
    """取会话（含 user_id，用来判归属）。不存在返回 None。"""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, title, user_id, created_at FROM sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_title(session_id, title):
    """更新会话标题（AI 总结的短标题）。失败静默，不影响主流程。"""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE sessions SET title = ? WHERE id = ?", (title, session_id)
        )
        conn.commit()
    finally:
        conn.close()


def delete_session(session_id, user_id=None):
    """删除会话。给了 user_id 就只删属于该用户的（归属校验）。"""
    conn = get_connection()
    try:
        if user_id is None:
            row = conn.execute(
                "SELECT id FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM sessions WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()
