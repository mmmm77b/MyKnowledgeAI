"""专业 Agent 角色（关键词路由 / 工具子集 / 提示词 / 落库）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import agent, agent_runs
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def no_mcp(monkeypatch):
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {})


def test_select_role_by_keywords():
    assert agent.select_role("这段 Python 代码为什么报错？") == "coder"
    assert agent.select_role("请讲解一下 RAG 的原理") == "tutor"
    assert agent.select_role("对比一下 RAG 和微调的研究方案") == "researcher"
    assert agent.select_role("帮我总结这个网页 https://example.com/a") == "web_reader"
    assert agent.select_role("把这篇内容整理进知识库") == "knowledge"
    assert agent.select_role("今天适合做什么") == "general"


def test_resolve_role_prefers_explicit_and_falls_back():
    assert agent.resolve_role("coder", "讲解一下 RAG") == "coder"
    assert agent.resolve_role("auto", "请讲解一下 RAG") == "tutor"
    assert agent.resolve_role("", "请讲解一下 RAG") == "tutor"
    assert agent.resolve_role("not_a_role", "请讲解一下 RAG") == "general"


def test_role_filters_tools_and_injects_prompt(no_mcp, monkeypatch):
    captured = {}

    def fake_chat_tools(messages, tools):
        captured["tools"] = sorted(t["function"]["name"] for t in tools)
        captured["system"] = messages[0]["content"]
        return {"tool_calls": [], "content": "done"}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat_tools)
    out = agent.run_agent("这段 Python 代码为什么报错", role="coder")

    assert out["role"] == "coder"
    assert out["role_label"] == "编程开发"
    assert captured["tools"] == ["remember", "search_kb", "summarize"]
    assert "编程开发" in captured["system"]


def test_general_role_has_all_builtin_tools(no_mcp, monkeypatch):
    captured = {}

    def fake_chat_tools(messages, tools):
        captured["tools"] = sorted(t["function"]["name"] for t in tools)
        return {"tool_calls": [], "content": "done"}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat_tools)
    out = agent.run_agent("你好", role="general")
    assert out["role"] == "general"
    assert captured["tools"] == ["fetch_url", "notify_user", "remember", "save_note",
                                 "search_kb", "summarize", "update_note_tags", "web_search"]


def test_auto_role_routes_and_injects_tutor_prompt(no_mcp, monkeypatch):
    captured = {}

    def fake_chat_tools(messages, tools):
        captured["system"] = messages[0]["content"]
        return {"tool_calls": [], "content": "done"}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat_tools)
    out = agent.run_agent("请讲解一下 RAG 的原理", role="auto")
    assert out["role"] == "tutor"
    assert out["role_label"] == "学习导师"
    assert "学习导师" in captured["system"]


def test_agent_endpoint_role_validation_and_recording(client, no_mcp, monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools",
                        lambda messages, tools: {"tool_calls": [], "content": "好的"})

    r = client.post("/agent", json={"question": "这段代码报错了", "role": "coder"})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "coder"
    assert body["role_label"] == "编程开发"
    saved = client.get(f"/agent/runs/{body['run_id']}").json()
    assert saved["agent_role"] == "coder"

    auto = client.post("/agent", json={"question": "请讲解一下 RAG 原理"})
    assert auto.json()["role"] == "tutor"
    runs = client.get("/agent/runs").json()["runs"]
    assert {run["agent_role"] for run in runs} == {"coder", "tutor"}

    assert client.post("/agent", json={"question": "hi", "role": "unknown"}).status_code == 400


def test_continue_run_accepts_role(client, no_mcp, monkeypatch):
    rid = agent_runs.record_run(0, "旧问题", "旧答案", [], status="max_steps")
    seen = {}

    def fake_run(q, max_steps=5, history=None, user_id=None, with_plan=False, role="auto"):
        seen["role"] = role
        return {"answer": "新答案", "steps": [], "status": "ok", "role": "tutor",
                "role_label": "学习导师"}

    monkeypatch.setattr(agent, "run_agent", fake_run)
    r = client.post(f"/agent/runs/{rid}/continue", json={"role": "tutor"})
    assert r.status_code == 200
    assert seen["role"] == "tutor"
    saved = client.get(f"/agent/runs/{r.json()['run_id']}").json()
    assert saved["agent_role"] == "tutor"
    assert client.post(f"/agent/runs/{rid}/continue", json={"role": "nope"}).status_code == 400
