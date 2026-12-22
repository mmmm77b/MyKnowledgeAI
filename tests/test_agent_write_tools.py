"""Agent 写操作工具：Tool 元数据（risk/needs_confirm/preview）与 agent_write_tools 的测试。"""

import json

import pytest

from backend import agent_write_tools, chunk_service
from backend.tools import Tool, ToolRegistry, builtin_tool, write_tool


@pytest.fixture
def fake_chunks(monkeypatch):
    """隔离向量化：记录切片调用，不碰 Ollama。"""
    calls = []

    def _fake(document_id, text):
        calls.append((document_id, text))
        return 2

    monkeypatch.setattr(chunk_service, "save_document_chunks", _fake)
    return calls


# ---------------------------------------------------------------- Tool 元数据

def test_read_tool_defaults_are_read_only():
    t = builtin_tool("echo", "回显", "text", lambda x: x)
    assert t.risk == "read" and t.is_write is False
    assert t.needs_confirm is False
    assert "需用户确认" not in t.prompt_line()


def test_write_tool_forces_confirmation():
    t = write_tool("save", "保存", {}, lambda a: "")
    assert t.risk == "write" and t.is_write is True
    assert t.needs_confirm is True
    assert "写操作" in t.prompt_line()

    # 即使显式传 needs_confirm=False，写操作也会被强制为 True
    t2 = Tool("x", "d", {}, lambda a: "", risk="write", needs_confirm=False)
    assert t2.needs_confirm is True

    t3 = write_tool("del", "删除", {}, lambda a: "", risk="destructive")
    assert t3.needs_confirm is True
    assert "破坏性" in t3.prompt_line()


def test_tool_rejects_unknown_risk():
    with pytest.raises(ValueError):
        Tool("bad", "d", {}, lambda a: "", risk="admin")


def test_preview_text_custom_and_fallback():
    t = write_tool("save", "d", {}, lambda a: "",
                   preview=lambda a: f"标题 {a.get('title')}")
    assert t.preview_text({"title": "A"}) == "标题 A"

    def boom(_):
        raise RuntimeError("preview failed")

    t2 = write_tool("x", "d", {}, lambda a: "", preview=boom)
    assert t2.preview_text({"a": 1}) == 'x({"a": 1})'

    t3 = write_tool("y", "d", {}, lambda a: "")
    assert t3.preview_text({"a": 1}) == 'y({"a": 1})'
    assert t3.preview_text(None) == "y({})"


def test_registry_write_helpers():
    r = ToolRegistry()
    r.register(builtin_tool("r", "d", "q", lambda x: x))
    w = write_tool("w", "d", {}, lambda a: "")
    r.register(w)
    assert r.is_write("w") is True
    assert r.is_write("r") is False
    assert r.is_write("missing") is False
    assert r.write_tools() == [w]
    assert [t.name for t in r.by_risk("read")] == ["r"]


def test_make_write_tools_metadata():
    tools_map = agent_write_tools.make_write_tools(lambda: 7)
    assert set(tools_map) == set(agent_write_tools.WRITE_TOOL_NAMES)
    for t in tools_map.values():
        assert t.risk == "write" and t.needs_confirm is True
        assert "properties" in t.schema


# ---------------------------------------------------------------- save_note

def test_save_note_persists_chunks_tags_and_dedupes(test_db, fake_chunks):
    t = agent_write_tools.make_write_tools(lambda: 3)["save_note"]
    out = json.loads(t.fn({
        "title": "RAG 笔记",
        "content": "RAG 是检索增强生成。",
        "tags": ["RAG", "检索"],
    }))
    assert out["ok"] is True
    doc_id = out["result"]["document_id"]
    assert out["result"]["chunks"] == 2
    assert out["result"]["tags"] == ["RAG", "检索"]
    assert fake_chunks == [(doc_id, "RAG 是检索增强生成。")]

    conn = test_db.get_connection()
    try:
        row = conn.execute(
            "SELECT title, filename, user_id, content, summary, status FROM documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        assert row["title"] == "RAG 笔记"
        assert row["filename"] == "RAG 笔记.md"
        assert row["user_id"] == 3
        assert row["content"] == "RAG 是检索增强生成。"
        assert row["status"] == "active"
        assert json.loads(row["summary"])["tags"] == ["RAG", "检索"]
    finally:
        conn.close()

    # 相同正文重复保存 → 幂等，不新增文档
    out2 = json.loads(t.fn({"title": "另一个标题", "content": "RAG 是检索增强生成。"}))
    assert out2["ok"] is True
    assert out2["result"]["duplicate"] is True
    assert out2["result"]["document_id"] == doc_id

    conn = test_db.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"] == 1
    finally:
        conn.close()


def test_save_note_is_scoped_per_user(test_db, fake_chunks):
    t0 = agent_write_tools.make_write_tools(lambda: 0)["save_note"]
    t1 = agent_write_tools.make_write_tools(lambda: 1)["save_note"]
    a = json.loads(t0.fn({"title": "A", "content": "同一段内容"}))
    b = json.loads(t1.fn({"title": "B", "content": "同一段内容"}))
    assert a["ok"] and b["ok"]
    assert a["result"]["document_id"] != b["result"]["document_id"]
    assert b["result"].get("duplicate") is not True


def test_save_note_validation(test_db):
    t = agent_write_tools.make_write_tools(lambda: 0)["save_note"]
    for args in (
        {"title": "", "content": "正文"},
        {"title": "标题", "content": "   "},
        {"title": "x" * (agent_write_tools.MAX_TITLE + 1), "content": "正文"},
        {"title": "标题", "content": "x" * (agent_write_tools.MAX_CONTENT + 1)},
        {"title": "标题", "content": "正文",
         "tags": [f"t{i}" for i in range(agent_write_tools.MAX_TAGS + 1)]},
    ):
        out = json.loads(t.fn(args))
        assert out["ok"] is False and out["error"]


def test_save_note_rolls_back_document_when_chunking_fails(test_db, monkeypatch):
    def boom(document_id, text):
        raise RuntimeError("embedding down")

    monkeypatch.setattr(chunk_service, "save_document_chunks", boom)
    t = agent_write_tools.make_write_tools(lambda: 0)["save_note"]
    out = json.loads(t.fn({"title": "标题", "content": "正文"}))
    assert out["ok"] is False
    assert "embedding down" in out["error"]

    conn = test_db.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------- update_note_tags

def test_update_note_tags_preserves_other_fields(test_db):
    conn = test_db.get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, user_id, title, summary) "
            "VALUES (?, ?, ?, ?, ?)",
            ("a.md", "正文", 0, "A",
             json.dumps({"tldr": "旧摘要", "tags": ["old"]}, ensure_ascii=False)),
        )
        doc_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    t = agent_write_tools.make_write_tools(lambda: 0)["update_note_tags"]
    out = json.loads(t.fn({"document_id": doc_id, "tags": "新标签, 第二个"}))
    assert out["ok"] is True
    assert out["result"]["tags"] == ["新标签", "第二个"]

    conn = test_db.get_connection()
    try:
        summary = json.loads(conn.execute(
            "SELECT summary FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()["summary"])
        assert summary["tldr"] == "旧摘要"
        assert summary["tags"] == ["新标签", "第二个"]
    finally:
        conn.close()

    # 空列表表示清空标签
    out2 = json.loads(t.fn({"document_id": doc_id, "tags": []}))
    assert out2["ok"] is True and out2["result"]["tags"] == []


def test_update_note_tags_validation_and_ownership(test_db):
    conn = test_db.get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, user_id, title) VALUES (?, ?, ?, ?)",
            ("a.md", "正文", 0, "A"),
        )
        doc_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    other = agent_write_tools.make_write_tools(lambda: 9)["update_note_tags"]
    res = json.loads(other.fn({"document_id": doc_id, "tags": ["x"]}))
    assert res["ok"] is False and "不存在" in res["error"]

    t = agent_write_tools.make_write_tools(lambda: 0)["update_note_tags"]
    assert json.loads(t.fn({"document_id": "abc", "tags": []}))["ok"] is False
    assert json.loads(t.fn({"document_id": doc_id}))["ok"] is False
    assert json.loads(t.fn({"document_id": 999999, "tags": []}))["ok"] is False


# ---------------------------------------------------------------- notify_user

def test_notify_user_writes_notification(test_db):
    t = agent_write_tools.make_write_tools(lambda: 5)["notify_user"]
    out = json.loads(t.fn({"title": "学习提醒", "content": "今天复习 RAG"}))
    assert out["ok"] is True
    nid = out["result"]["notification_id"]

    conn = test_db.get_connection()
    try:
        row = conn.execute(
            "SELECT user_id, text FROM notifications WHERE id = ?", (nid,)
        ).fetchone()
        assert row["user_id"] == 5
        assert row["text"] == "学习提醒：今天复习 RAG"
    finally:
        conn.close()

    assert json.loads(t.fn({"content": "   "}))["ok"] is False
    assert json.loads(t.fn({"content": "x" * (agent_write_tools.MAX_NOTIFY + 1)}))["ok"] is False


# ---------------------------------------------------------------- 预览

def test_previews_are_human_readable_and_never_raise():
    tools_map = agent_write_tools.make_write_tools(lambda: 0)
    save_preview = tools_map["save_note"].preview_text(
        {"title": "RAG 笔记", "content": "正文内容", "tags": ["RAG"]}
    )
    assert "新建笔记《RAG 笔记》" in save_preview
    assert "正文 4 字" in save_preview
    assert "标签：RAG" in save_preview

    tags_preview = tools_map["update_note_tags"].preview_text(
        {"document_id": 12, "tags": ["a", "b"]}
    )
    assert "文档 #12" in tags_preview and "a、b" in tags_preview

    notify_preview = tools_map["notify_user"].preview_text({"content": "hello"})
    assert "发送站内通知：hello" in notify_preview

    # 非法参数也不抛错
    assert tools_map["save_note"].preview_text(None)
    assert tools_map["update_note_tags"].preview_text({"document_id": 1, "tags": 123})
