"""MCP Server 侧（backend/mcp_server.py）的测试：工具注册 + 调用。"""

import asyncio
import json

from backend.mcp_server import mcp


def test_mcp_server_registers_three_tools():
    tools = asyncio.run(mcp.list_tools())
    names = sorted(t.name for t in tools)
    assert names == ["ask_kb", "kb_stats", "search_kb"]


def test_mcp_kb_stats_tool(test_db):
    r = asyncio.run(mcp.call_tool("kb_stats", {}))
    data = json.loads(r.content[0].text)
    assert "documents" in data and "chunks" in data


def test_mcp_search_kb_tool(test_db, monkeypatch):
    from backend import hybrid_search as hs
    monkeypatch.setattr(hs, "hybrid_search",
                        lambda **kw: [{"content": "片段A", "similarity": 0.9,
                                       "document_id": 1, "title": "doc"}])
    r = asyncio.run(mcp.call_tool("search_kb", {"query": "RAG", "top_k": 2}))
    data = json.loads(r.content[0].text)
    assert data["count"] == 1
    assert data["results"][0]["content"] == "片段A"


def test_mcp_search_kb_uses_relevance_setting(test_db, monkeypatch):
    from backend import app_settings
    from backend import hybrid_search as hs
    captured = {}

    def fake(query, top_k=3, use_rerank=False):
        captured["use_rerank"] = use_rerank
        return []

    monkeypatch.setattr(hs, "hybrid_search", fake)
    monkeypatch.setattr(app_settings, "use_rerank", lambda: True)

    data = json.loads(asyncio.run(
        mcp.call_tool("search_kb", {"query": "戚风蛋糕怎么烤不塌？", "top_k": 2})
    ).content[0].text)

    assert captured["use_rerank"] is True
    assert data["count"] == 0


def test_mcp_search_kb_returns_document_title(test_db, monkeypatch):
    from backend import hybrid_search as hs
    monkeypatch.setattr(hs, "hybrid_search", lambda **kw: [
        {"content": "片段A", "document_id": 17, "title": "检索增强生成 RAG 入门",
         "score": 0.9}
    ])
    data = json.loads(asyncio.run(
        mcp.call_tool("search_kb", {"query": "RAG", "top_k": 2})
    ).content[0].text)
    assert data["results"][0]["title"] == "检索增强生成 RAG 入门"


def test_mcp_server_lists_resources_and_prompts():
    resources = asyncio.run(mcp.list_resources())
    uris = [str(r.uri) for r in resources]
    assert "kb://documents" in uris

    templates = asyncio.run(mcp.list_resource_templates())
    template_uris = [str(t.uri_template) for t in templates]
    assert any("kb://documents/" in uri and "doc_id" in uri for uri in template_uris)

    prompts = asyncio.run(mcp.list_prompts())
    assert sorted(p.name for p in prompts) == ["ask_kb", "explain_document"]


def test_mcp_documents_resource(test_db):
    from backend import database

    conn = database.get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, user_id, title, status, summary) "
            "VALUES (?, ?, 0, ?, 'active', ?)",
            ("rag.md", "RAG 是先检索再生成。" * 10, "RAG 入门", "RAG 摘要"),
        )
        doc_id = cur.lastrowid
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content, embedding) VALUES (?, 0, ?, ?)",
            (doc_id, "片段", "[]"),
        )
        conn.commit()
    finally:
        conn.close()

    listing = json.loads(asyncio.run(mcp.read_resource("kb://documents"))[0].content)
    assert listing["count"] == 1
    entry = listing["documents"][0]
    assert entry["id"] == doc_id
    assert entry["title"] == "RAG 入门"
    assert entry["chunk_count"] == 1

    detail = json.loads(asyncio.run(mcp.read_resource(f"kb://documents/{doc_id}"))[0].content)
    assert detail["title"] == "RAG 入门"
    assert "RAG 是先检索再生成。" in detail["content"]
    assert detail["summary"] == "RAG 摘要"
    assert detail["truncated"] is False

    missing = json.loads(asyncio.run(mcp.read_resource("kb://documents/999999"))[0].content)
    assert "不存在" in missing["error"]
    bad = json.loads(asyncio.run(mcp.read_resource("kb://documents/abc"))[0].content)
    assert "整数" in bad["error"]


def test_mcp_prompts_render_messages(test_db):
    result = asyncio.run(mcp.get_prompt("ask_kb", {"question": "什么是 RAG？", "top_k": "5"}))
    text = result.messages[0].content.text
    assert "什么是 RAG？" in text
    assert "top_k=5" in text and "search_kb" in text

    explained = asyncio.run(mcp.get_prompt("explain_document", {"document_id": "12"}))
    text2 = explained.messages[0].content.text
    assert "kb://documents/12" in text2
    assert "beginner" in text2
