"""数据导出 / 备份：把知识库导出成 JSON 或 Markdown。

用途：本地数据要能带走（备份、迁移、换机器）。
不改数据库、不依赖 Ollama。
"""

from datetime import datetime, timezone

from backend.database import get_connection


def _rows(conn, sql, params=()):
    """读一张表；表不存在时返回 []（有些表是懒建的，比如 scheduler_state）。"""
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    except Exception:
        return []


_DOC_SQL = (
    "SELECT id, filename, title, source_url, summary, content, created_at, "
    "status, space_id, parse_meta FROM documents"
)


def export_json(user_id=None, space_id=None):
    """把知识库导成一个 dict（JSON 结构）。user_id=None 导全部。

    space_id=None 导全部；space_id 给了只导该知识空间的文档（0 = 未分组）。
    """
    conn = get_connection()
    try:
        if user_id is None:
            if space_id is None:
                documents = _rows(conn, _DOC_SQL + " ORDER BY id")
            else:
                documents = _rows(conn, _DOC_SQL + " WHERE COALESCE(space_id,0)=? ORDER BY id",
                                  (space_id,))
            sessions = _rows(conn, "SELECT * FROM sessions ORDER BY id")
            messages = _rows(conn, "SELECT * FROM messages ORDER BY id")
        else:
            if space_id is None:
                documents = _rows(conn, _DOC_SQL + " WHERE user_id = ? ORDER BY id", (user_id,))
            else:
                documents = _rows(conn, _DOC_SQL + " WHERE user_id = ? AND COALESCE(space_id,0)=? ORDER BY id",
                                  (user_id, space_id))
            sessions = _rows(conn, "SELECT * FROM sessions WHERE user_id = ? ORDER BY id", (user_id,))
            messages = _rows(
                conn,
                "SELECT m.* FROM messages m JOIN sessions s ON s.id = m.session_id "
                "WHERE s.user_id = ? ORDER BY m.id",
                (user_id,),
            )
        items = _rows(conn, "SELECT * FROM items ORDER BY id")
        sources = _rows(conn, "SELECT * FROM sources ORDER BY id")
        scheduler_state = _rows(conn, "SELECT * FROM scheduler_state")
    finally:
        conn.close()

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "version": 1,
        "documents": documents,
        "items": items,
        "sources": sources,
        "scheduler_state": scheduler_state,
        "sessions": sessions,
        "messages": messages,
    }


def export_markdown(user_id=None, space_id=None):
    """把知识库导成一份 Markdown（人看得懂的那种）。space_id 可选过滤空间。"""
    import json as _json

    data = export_json(user_id=user_id, space_id=space_id)
    lines = [
        "# MyKnowledgeAI 知识库导出",
        "",
        f"> 导出时间：{data['exported_at']}",
        f"> 文档 {len(data['documents'])} 篇",
        "",
        "---",
        "",
    ]

    for i, doc in enumerate(data["documents"], 1):
        title = doc.get("title") or doc.get("filename") or f"文档 {doc['id']}"
        lines.append(f"## {i}. {title}")
        lines.append("")

        meta = []
        if doc.get("source_url"):
            meta.append(f"- 来源：{doc['source_url']}")
        if doc.get("created_at"):
            meta.append(f"- 时间：{doc['created_at']}")
        if meta:
            lines.extend(meta)
            lines.append("")

        # 结构化笔记
        note_raw = doc.get("summary")
        note = None
        if note_raw:
            try:
                note = _json.loads(note_raw)
            except (ValueError, TypeError):
                note = None
        if isinstance(note, dict):
            if note.get("tldr"):
                lines.append(f"**一句话**：{note['tldr']}")
                lines.append("")
            if note.get("points"):
                lines.append("**知识点**：")
                for p in note["points"]:
                    lines.append(f"- {p}")
                lines.append("")
            if note.get("lecture"):
                lines.append(note["lecture"])
                lines.append("")

        content = (doc.get("content") or "").strip()
        if content:
            lines.append("### 原文")
            lines.append("")
            lines.append(content)
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)
