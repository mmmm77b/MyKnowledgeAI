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
