"""Agent 写操作工具（第 1 批）：保存笔记 / 改笔记标签 / 发站内通知。

设计：
- 统一返回 JSON 字符串：成功 {"ok": true, "result": {...}, "message": "..."}；
  失败 {"ok": false, "error": "..."}，不抛异常（错误会作为 Observation 交回模型）。
- 全部用 tools.write_tool 构造（risk="write"，needs_confirm=True）：
  模型只能提出操作，真正执行前必须经过用户确认。
- 所有读写都带 user_id（调用时由 get_user_id 回调取），不能跨用户操作。
- 参数严格校验，不做猜测性修补；save_note 用正文 md5 去重，重复保存返回已有文档（幂等）。
"""

import hashlib
import json
import re

from backend.database import get_connection
from backend.logging_utils import get_logger
from backend.tools import write_tool

log = get_logger("agent_write_tools")

MAX_TITLE = 200
MAX_CONTENT = 50000
MAX_TAGS = 20
MAX_TAG_LEN = 40
MAX_NOTIFY = 1000


# ---------------------------------------------------------------- JSON 返回

def _ok(result=None, message=""):
    payload = {"ok": True}
    if result is not None:
        payload["result"] = result
    if message:
        payload["message"] = message
    return payload


def _err(error):
    return {"ok": False, "error": str(error)}


# ---------------------------------------------------------------- 参数解析

def _parse_tags(raw, *, required=False):
    """把 tags（列表或逗号/顿号分隔字符串）规范化：去空、去重、限数量与长度。"""
    if raw is None:
        if required:
            raise ValueError("tags 不能为空")
        return []
    if isinstance(raw, str):
        items = [p.strip() for p in re.split(r"[,，、;；]", raw)]
    elif isinstance(raw, (list, tuple)):
        items = [str(p).strip() for p in raw]
    else:
        raise ValueError("tags 必须是字符串列表")
    out = []
    for item in items:
        if not item:
            continue
        if len(item) > MAX_TAG_LEN:
            raise ValueError(f"单个标签不能超过 {MAX_TAG_LEN} 个字符")
        if item not in out:
            out.append(item)
    if len(out) > MAX_TAGS:
        raise ValueError(f"标签最多 {MAX_TAGS} 个")
    if required and not out:
        raise ValueError("tags 不能为空")
    return out


def _parse_document_id(raw):
    if isinstance(raw, bool):
        raise ValueError("document_id 必须是整数")
    try:
        document_id = int(raw)
    except (TypeError, ValueError):
        raise ValueError("document_id 必须是整数")
    if document_id <= 0:
        raise ValueError("document_id 必须是正整数")
    return document_id


# ---------------------------------------------------------------- 工具实现（核心函数返回 dict）

def save_note(args, uid):
    """把一段内容保存为知识库笔记（documents + 切片向量）。"""
    args = args or {}
    title = str(args.get("title") or "").strip()
    content = str(args.get("content") or "").strip()
    if not title:
        raise ValueError("title 不能为空")
    if len(title) > MAX_TITLE:
        raise ValueError(f"标题不能超过 {MAX_TITLE} 个字符")
    if not content:
        raise ValueError("content 不能为空")
    if len(content) > MAX_CONTENT:
        raise ValueError(f"正文不能超过 {MAX_CONTENT} 个字符")
    tags = _parse_tags(args.get("tags"))

    md5 = hashlib.md5(content.encode("utf-8")).hexdigest()
    conn = get_connection()
    try:
        dup = conn.execute(
            "SELECT id, title FROM documents WHERE user_id = ? AND md5 = ?",
            (uid, md5),
        ).fetchone()
        if dup:
            return _ok(
                {"document_id": dup["id"], "title": dup["title"],
                 "duplicate": True, "tags": tags},
                f"相同内容的笔记已存在（文档 #{dup['id']}），未重复保存",
            )

        summary = json.dumps({"tags": tags}, ensure_ascii=False) if tags else None
        cur = conn.execute(
            """INSERT INTO documents
               (filename, content, user_id, title, status, md5, enrich, summary)
               VALUES (?, ?, ?, ?, 'active', ?, 'done', ?)""",
            (title + ".md", content, uid, title, md5, summary),
        )
        document_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    # 切片 + 向量化（Ollama 不可用时 chunk_service 内部会降级为仅文本）
    from backend import chunk_service
    try:
        chunk_count = chunk_service.save_document_chunks(document_id, content)
    except Exception:
        # 切片失败 → 删掉刚建的文档，避免留下无法检索的空壳
        conn = get_connection()
        try:
            conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            conn.commit()
        finally:
            conn.close()
        raise

    return _ok(
        {"document_id": document_id, "title": title, "tags": tags,
         "chunks": chunk_count},
        f"已保存笔记《{title}》到知识库（文档 #{document_id}，{chunk_count} 个片段）",
    )


def update_note_tags(args, uid):
    """更新某篇文档的标签（只改 summary.tags，不改正文）。"""
    args = args or {}
    document_id = _parse_document_id(args.get("document_id"))
    if "tags" not in args:
        raise ValueError("tags 不能为空")
    tags = _parse_tags(args.get("tags"), required=False)

    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, summary FROM documents WHERE id = ? AND user_id = ?",
            (document_id, uid),
        ).fetchone()
        if row is None:
            raise ValueError(f"文档 #{document_id} 不存在或不属于当前用户")
        note = {}
        try:
            parsed = json.loads(row["summary"] or "{}")
            if isinstance(parsed, dict):
                note = parsed
        except (TypeError, json.JSONDecodeError):
            note = {}
        note["tags"] = tags
        conn.execute(
            "UPDATE documents SET summary = ? WHERE id = ? AND user_id = ?",
            (json.dumps(note, ensure_ascii=False), document_id, uid),
        )
        conn.commit()
    finally:
        conn.close()

    tail = f"：{'、'.join(tags)}" if tags else "（已清空）"
    return _ok(
        {"document_id": document_id, "tags": tags},
        f"已更新文档 #{document_id} 的标签{tail}",
    )


def notify_user(args, uid):
    """给当前用户发一条站内通知。"""
    args = args or {}
    title = str(args.get("title") or "").strip()
    content = str(args.get("content") or args.get("text") or "").strip()
    if not content:
        raise ValueError("content 不能为空")
    if len(content) > MAX_NOTIFY:
        raise ValueError(f"通知内容不能超过 {MAX_NOTIFY} 个字符")
    text = f"{title}：{content}" if title else content
    if len(text) > MAX_NOTIFY + 100:
        text = text[:MAX_NOTIFY + 100]

    from backend import notifications
    nid = notifications.add(uid, text)
    return _ok({"notification_id": nid}, f"已发送站内通知（#{nid}）")


# ---------------------------------------------------------------- 预览（确认卡片用，不抛错）

def _preview_save_note(args):
    args = args or {}
    title = str(args.get("title") or "（未命名）").strip() or "（未命名）"
    content = str(args.get("content") or "")
    try:
        tags = _parse_tags(args.get("tags"))
    except ValueError:
        tags = []
    parts = [f"新建笔记《{title[:60]}》", f"正文 {len(content)} 字"]
    if tags:
        parts.append(f"标签：{'、'.join(tags)[:80]}")
    return "，".join(parts)


def _preview_update_tags(args):
    args = args or {}
    document_id = args.get("document_id", "?")
    try:
        tags = _parse_tags(args.get("tags"))
        tags_text = "、".join(tags) if tags else "（清空）"
    except ValueError:
        tags_text = str(args.get("tags"))
    return f"修改文档 #{document_id} 的标签为：{tags_text[:100]}"


def _preview_notify(args):
    args = args or {}
    title = str(args.get("title") or "").strip()
    content = str(args.get("content") or args.get("text") or "").strip()
    text = f"{title}：{content}" if title else content
    return f"发送站内通知：{text[:100]}"


# ---------------------------------------------------------------- Tool 构造

SAVE_NOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "笔记标题"},
        "content": {"type": "string", "description": "笔记正文"},
        "tags": {"type": "array", "items": {"type": "string"},
                 "description": "标签列表（可选）"},
    },
    "required": ["title", "content"],
}

UPDATE_TAGS_SCHEMA = {
    "type": "object",
    "properties": {
        "document_id": {"type": "integer", "description": "要修改的文档 id"},
        "tags": {"type": "array", "items": {"type": "string"},
                 "description": "新的标签列表（传空列表表示清空）"},
    },
    "required": ["document_id", "tags"],
}

NOTIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "通知标题（可选）"},
        "content": {"type": "string", "description": "通知正文"},
    },
    "required": ["content"],
}

WRITE_TOOL_NAMES = ("save_note", "update_note_tags", "notify_user")


def _resolve_uid(get_user_id):
    try:
        uid = get_user_id() if callable(get_user_id) else None
    except Exception:
        uid = None
    return 0 if uid is None else uid


def _tool_fn(core, get_user_id):
    """把核心函数包成 Tool.fn：返回 JSON 字符串，异常转成 {"ok": false}。"""
    def _fn(args):
        try:
            payload = core(args or {}, _resolve_uid(get_user_id))
        except ValueError as exc:
            return json.dumps(_err(exc), ensure_ascii=False)
        except Exception as exc:
            log.warning("写工具 %s 执行失败：%s", core.__name__, exc)
            return json.dumps(_err(f"{type(exc).__name__}: {exc}"), ensure_ascii=False)
        return json.dumps(payload, ensure_ascii=False)
    return _fn


def make_write_tools(get_user_id=None):
    """构建第 1 批写工具（name -> Tool）。

    get_user_id 在工具真正执行时才调用，返回当前用户 id（None 视为 0）。
    """
    return {
        t.name: t for t in (
            write_tool(
                "save_note",
                "把一段内容保存为知识库笔记（写入文档并切片向量化）",
                SAVE_NOTE_SCHEMA,
                _tool_fn(save_note, get_user_id),
                preview=_preview_save_note,
            ),
            write_tool(
                "update_note_tags",
                "更新知识库某篇文档的标签（只改标签，不改正文）",
                UPDATE_TAGS_SCHEMA,
                _tool_fn(update_note_tags, get_user_id),
                preview=_preview_update_tags,
            ),
            write_tool(
                "notify_user",
                "给当前用户发一条站内通知",
                NOTIFY_SCHEMA,
                _tool_fn(notify_user, get_user_id),
                preview=_preview_notify,
            ),
        )
    }
