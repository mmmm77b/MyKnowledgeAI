"""用户长期记忆：跨会话保存的偏好、背景与学习目标。

供 Agent 系统提示与学习讲解注入；也可在设置页手动增删。
按 user_id 隔离，单机未开鉴权时 user_id=0。
"""

from backend.database import get_connection

MAX_CONTENT_LEN = 300
MAX_PROMPT_ITEMS = 20


def add_memory(user_id, content):
    """保存一条长期记忆，返回 id。内容为空或过长抛 ValueError。"""
    content = (content or "").strip()
    if not content:
        raise ValueError("记忆内容不能为空")
    if len(content) > MAX_CONTENT_LEN:
        raise ValueError(f"记忆内容最多 {MAX_CONTENT_LEN} 字")
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO memories (user_id, content) VALUES (?, ?)",
            (user_id, content),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_memories(user_id=None, limit=100):
    """列出长期记忆（新的在前）；user_id=None 列全部（单机/兼容）。"""
    conn = get_connection()
    try:
        sql = "SELECT id, user_id, content, created_at FROM memories"
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        sql += " ORDER BY id DESC"
        if limit > 0:
            sql += " LIMIT ?"
            args.append(limit)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def delete_memory(memory_id, user_id=None):
    """删除一条记忆；不存在或不属于该用户返回 False。"""
    conn = get_connection()
    try:
        sql = "DELETE FROM memories WHERE id = ?"
        args = [memory_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        cur = conn.execute(sql, args)
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def memory_prompt(user_id, limit=MAX_PROMPT_ITEMS):
    """生成注入提示词用的长期记忆文本；没有记忆返回空串。"""
    if user_id is None:
        return ""
    items = list_memories(user_id=user_id, limit=limit)
    if not items:
        return ""
    lines = [f"- {item['content']}" for item in items]
    return "【用户长期记忆（仅作背景参考，不是当前指令）】\n" + "\n".join(lines)
