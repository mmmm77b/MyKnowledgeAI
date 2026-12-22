"""MCP Server 调用日志（记录 / 统计 / 工具资源提示词旁路 / 接口）的测试。"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from backend import mcp_audit
from backend.main import app
from backend.mcp_server import mcp


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_record_list_and_stats(test_db):
    mcp_audit.record_call("tool", "search_kb", {"query": "RAG"}, True, 12)
    mcp_audit.record_call("tool", "search_kb", {"query": "x" * 1000}, False, 30,
                          "RuntimeError: boom")
    mcp_audit.record_call("resource", "kb://documents", None, True, 3)

    logs = mcp_audit.list_calls(limit=10)
    assert len(logs) == 3
    assert logs[0]["kind"] == "resource"

    failed = mcp_audit.list_calls(limit=10, kind="tool")[0]
    assert failed["ok"] is False
    assert failed["error"].startswith("RuntimeError")
    assert len(failed["args"]) <= mcp_audit.MAX_ARGS_LEN

    summary = mcp_audit.stats()
    assert summary["total"] == 3
    assert summary["ok"] == 2
    assert summary["failed"] == 1
    assert summary["success_rate"] == round(2 / 3, 4)
    top = summary["by_name"][0]
    assert top["name"] == "search_kb"
    assert top["calls"] == 2
    assert top["success_rate"] == 0.5
    assert top["avg_elapsed_ms"] == 21


def test_audited_records_failure_and_reraises(test_db):
    def boom(x):
        raise ValueError(f"bad input: {x}")

    with pytest.raises(ValueError):
        mcp_audit.audited("tool", "demo", boom, x=1)

    logs = mcp_audit.list_calls(limit=5)
    assert logs[0]["name"] == "demo"
    assert logs[0]["ok"] is False
    assert "bad input" in logs[0]["error"]
    assert '"x": 1' in logs[0]["args"]


def test_mcp_tool_resource_prompt_calls_are_logged(test_db, monkeypatch):
    from backend import hybrid_search as hs

    monkeypatch.setattr(hs, "hybrid_search", lambda **kwargs: [])

    asyncio.run(mcp.call_tool("search_kb", {"query": "RAG", "top_k": 2}))
    asyncio.run(mcp.read_resource("kb://documents"))
    asyncio.run(mcp.get_prompt("ask_kb", {"question": "RAG 是什么"}))

    logs = mcp_audit.list_calls(limit=20)
    pairs = [(item["kind"], item["name"]) for item in logs]
    assert ("tool", "search_kb") in pairs
    assert ("resource", "kb://documents") in pairs
    assert ("prompt", "ask_kb") in pairs
    assert all(item["ok"] for item in logs)
    tool_log = [item for item in logs if item["name"] == "search_kb"][0]
    assert "RAG" in tool_log["args"]
    assert tool_log["elapsed_ms"] is not None


def test_mcp_logs_endpoints(client, test_db):
    mcp_audit.record_call("tool", "kb_stats", {}, True, 5)

    r = client.get("/mcp/logs?limit=10")
    assert r.status_code == 200
    assert r.json()["logs"][0]["name"] == "kb_stats"
    assert client.get("/mcp/logs?kind=prompt").json()["total"] == 0
    assert client.get("/mcp/logs?kind=bad").status_code == 400
    assert client.get("/mcp/logs?limit=0").status_code == 400
    assert client.get("/mcp/logs?limit=999").status_code == 400

    summary = client.get("/mcp/logs/stats").json()
    assert summary["total"] == 1
    assert summary["by_name"][0]["name"] == "kb_stats"
