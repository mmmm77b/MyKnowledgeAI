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
