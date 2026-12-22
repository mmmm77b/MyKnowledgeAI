"""Agent 工具权限确认（审批挂起 / 允许 / 拒绝 / 设置项）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import agent, app_settings
from backend.main import app
from backend.tools import Tool


@pytest.fixture
def client(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "app_settings.json")
    with TestClient(app) as c:
        yield c


def _mcp_tool(calls):
    def _fn(args):
        calls.append(args)
        return "file content"

    return Tool(name="mcp__fs__read_file", desc="读文件",
                schema={"type": "object"}, fn=_fn, source="mcp:fs")


def _fake_chat_sequence(monkeypatch, tool_name="mcp__fs__read_file"):
    def fake_chat(messages, tools):
        last = messages[-1].get("content") or ""
        if last.startswith("Observation:"):
            if "用户拒绝" in last:
                return {"tool_calls": [], "content": "好的，不执行该工具"}
            return {"tool_calls": [], "content": "读完了"}
        return {"tool_calls": [{"name": tool_name, "arguments": {"path": "a.txt"}}],
                "content": ""}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat)


def test_approval_patterns(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    monkeypatch.delenv("MKAI_AGENT_APPROVAL_TOOLS", raising=False)

    assert agent._requires_approval("mcp__fs__read_file") is True
    assert agent._requires_approval("search_kb") is False

    monkeypatch.setenv("MKAI_AGENT_APPROVAL_TOOLS", "remember, search_kb")
    assert agent._requires_approval("remember") is True
    assert agent._requires_approval("search_kb") is True
    assert agent._requires_approval("mcp__fs__read_file") is False

    monkeypatch.setenv("MKAI_AGENT_APPROVAL_TOOLS", "")
    assert agent._requires_approval("mcp__fs__read_file") is False


def test_agent_pauses_for_approval(test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)

    out = agent.run_agent("读一下 a.txt")
    assert out["status"] == "pending_approval"
    assert out["answer"] == ""
    assert out["pending"]["tool"] == "mcp__fs__read_file"
    assert out["pending"]["args"] == {"path": "a.txt"}
    assert calls == []  # 未确认前绝不执行
    assert any(s.get("type") == "approval_required" for s in out["steps"])
    assert out["_checkpoint"]["action"] == "mcp__fs__read_file"


def test_resume_approved_and_rejected(test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)

    paused = agent.run_agent("读一下 a.txt")
    approved = agent.resume_agent_with_approval(paused["_checkpoint"], True)
    assert approved["status"] == "ok"
    assert approved["answer"] == "读完了"
    assert calls == [{"path": "a.txt"}]
    assert any(s.get("type") == "tool" and s.get("approved") for s in approved["steps"])

    paused2 = agent.run_agent("再读一次")
    rejected = agent.resume_agent_with_approval(paused2["_checkpoint"], False)
    assert rejected["status"] == "ok"
    assert rejected["answer"] == "好的，不执行该工具"
    assert len(calls) == 1  # 拒绝后不执行
    assert any(s.get("type") == "tool_rejected" for s in rejected["steps"])


def test_approval_endpoint_flow(client, test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)

    r = client.post("/agent", json={"question": "读一下 a.txt"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending_approval"
    assert body["approval_id"]
    assert body["pending"]["tool"] == "mcp__fs__read_file"
    assert "_checkpoint" not in body
    assert calls == []

    decision = client.post(f"/agent/approvals/{body['approval_id']}", json={"approved": True})
    assert decision.status_code == 200
    done = decision.json()
    assert done["status"] == "ok"
    assert done["answer"] == "读完了"
    assert done["approved"] is True
    assert done["run_id"]
    assert calls == [{"path": "a.txt"}]

    # 已处理过的确认不能重复提交
    assert client.post(f"/agent/approvals/{body['approval_id']}",
                       json={"approved": True}).status_code == 409
    assert client.post("/agent/approvals/999999", json={"approved": True}).status_code == 404

    # 拒绝路径
    r2 = client.post("/agent", json={"question": "再读一次"})
    aid2 = r2.json()["approval_id"]
    rej = client.post(f"/agent/approvals/{aid2}", json={"approved": False})
    assert rej.json()["answer"] == "好的，不执行该工具"
    assert len(calls) == 1


def test_settings_approval_tools_validation(client, monkeypatch):
    monkeypatch.delenv("MKAI_AGENT_APPROVAL_TOOLS", raising=False)
    r = client.put("/settings", json={"agent_approval_tools": "mcp__*, remember"})
    assert r.status_code == 200
    assert r.json()["agent_approval_tools"] == "mcp__*,remember"

    s = client.get("/settings").json()
    assert s["system"]["agent_approval_tools"] == "mcp__*,remember"

    assert client.put("/settings", json={"agent_approval_tools": "bad pattern!"}).status_code == 400
    many = ",".join(["x"] * 21)
    assert client.put("/settings", json={"agent_approval_tools": many}).status_code == 400
