"""用户长期记忆（CRUD + Agent/学习讲解注入）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import agent, learning, memory
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_memory_crud_and_user_isolation(test_db):
    mid = memory.add_memory(0, "  我是 Java 转 Python，喜欢先看原理  ")
    other = memory.add_memory(1, "别人的记忆")

    items = memory.list_memories(user_id=0)
    assert [m["content"] for m in items] == ["我是 Java 转 Python，喜欢先看原理"]
    assert all(m["id"] != other for m in items)

    assert memory.delete_memory(other, user_id=0) is False
    assert memory.delete_memory(mid, user_id=0) is True
    assert memory.list_memories(user_id=0) == []


def test_memory_validation(test_db):
    with pytest.raises(ValueError):
        memory.add_memory(0, "   ")
    with pytest.raises(ValueError):
        memory.add_memory(0, "x" * (memory.MAX_CONTENT_LEN + 1))


def test_memory_prompt_empty_and_filled(test_db):
    assert memory.memory_prompt(0) == ""
    assert memory.memory_prompt(None) == ""

    memory.add_memory(0, "我在学 RAG")
    memory.add_memory(0, "偏好中文回答")
    text = memory.memory_prompt(0)
    assert "用户长期记忆" in text
    assert "- 偏好中文回答" in text and "- 我在学 RAG" in text


def test_memory_endpoints(client):
    r = client.post("/memories", json={"content": "我喜欢先看原理"})
    assert r.status_code == 200
    mid = r.json()["id"]

    listed = client.get("/memories").json()
    assert listed["total"] == 1
    assert listed["memories"][0]["content"] == "我喜欢先看原理"

    assert client.post("/memories", json={"content": " "}).status_code == 400
    assert client.get("/memories?limit=0").status_code == 400
    assert client.delete("/memories/999999").status_code == 404
    assert client.delete(f"/memories/{mid}").status_code == 200
    assert client.get("/memories").json()["total"] == 0


def test_agent_injects_memory_into_system_prompt(test_db, monkeypatch):
    memory.add_memory(0, "回答时先给一句话结论")
    seen = {}

    def fake_chat_tools(messages, tools):
        seen["messages"] = messages
        return {"tool_calls": [], "content": "结论：测试"}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat_tools)
    out = agent.run_agent("解释一下 RAG", user_id=0)
    assert out["answer"] == "结论：测试"
    system = seen["messages"][0]["content"]
    assert "【用户长期记忆" in system
    assert "- 回答时先给一句话结论" in system


def test_agent_remember_tool_saves_memory(test_db, monkeypatch):
    calls = {"n": 0}

    def fake_chat_tools(messages, tools):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"tool_calls": [{"name": "remember",
                                    "arguments": {"content": "我喜欢先看原理再看代码"}}],
                    "content": ""}
        return {"tool_calls": [], "content": "好的，已记住"}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat_tools)
    out = agent.run_agent("请记住我喜欢先看原理再看代码", user_id=0)
    assert out["answer"] == "好的，已记住"
    items = memory.list_memories(user_id=0)
    assert [m["content"] for m in items] == ["我喜欢先看原理再看代码"]


def test_learning_prompt_includes_memory(test_db, monkeypatch):
    memory.add_memory(0, "我有 Java 基础")
    seen = {}

    def fake_search(**kwargs):
        return [{"title": "RAG 文档", "content": "RAG 先检索再生成"}]

    def fake_llm(prompt, **kwargs):
        seen["prompt"] = prompt
        return ('{"explanation": "讲解内容", "key_points": ["要点"], '
                '"quiz": [{"question": "q", "options": ["a", "b", "c", "d"], '
                '"answer_index": 0, "explanation": "e"}]}')

    monkeypatch.setattr(learning, "hybrid_search", fake_search)
    monkeypatch.setattr(learning, "chat_with_llm", fake_llm)
    out = learning.build_lesson("RAG", level="beginner", user_id=0)
    assert out["explanation"] == "讲解内容"
    assert "【用户长期记忆" in seen["prompt"]
    assert "- 我有 Java 基础" in seen["prompt"]
