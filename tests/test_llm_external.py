"""外部大模型接口（llm.py vision/tools + 配置）的测试，不真联网。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend import llm
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_save_and_load_config(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CONFIG_PATH", tmp_path / "llm_config.json")
    llm.save_config({"base_url": "https://api.deepseek.com/v1",
                     "api_key": "sk-x", "model": "deepseek-chat"})
    assert llm._load_config()["model"] == "deepseek-chat"
    assert llm._openai_base_url() == "https://api.deepseek.com/v1"
    assert llm._openai_model() == "deepseek-chat"
    assert llm._openai_api_key() == "sk-x"


def test_env_overrides_file(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CONFIG_PATH", tmp_path / "c.json")
    llm.save_config({"base_url": "https://file.example/v1", "model": "file-model"})
    monkeypatch.setenv("MKAI_LLM_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("MKAI_LLM_MODEL", "env-model")
    assert llm._openai_base_url() == "https://env.example/v1"
    assert llm._openai_model() == "env-model"
    monkeypatch.delenv("MKAI_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("MKAI_LLM_MODEL", raising=False)


def test_chat_with_vision_openai(monkeypatch):
    monkeypatch.setattr(llm, "_openai_base_url", lambda: "https://x/v1")
    captured = {}

    def fake_chat(messages):
        captured["messages"] = messages
        return "图片描述：一只猫"

    monkeypatch.setattr(llm, "_openai_chat", fake_chat)
    out = llm.chat_with_vision("描述图片", b"\x89PNG fake")
    assert out == "图片描述：一只猫"
    content = captured["messages"][0]["content"]
    assert content[0]["type"] == "text"
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_chat_with_tools_openai(monkeypatch):
    class Resp:
        def raise_for_status(self): pass

        def json(self):
            return {"choices": [{"message": {"tool_calls": [
                {"function": {"name": "search_kb",
                              "arguments": json.dumps({"query": "RAG"})}}]}}]}

    monkeypatch.setattr(llm, "_openai_base_url", lambda: "https://x/v1")
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: Resp())
    calls = llm.chat_with_tools([{"role": "user", "content": "q"}],
                                [{"type": "function", "function": {"name": "search_kb"}}])
    assert calls["tool_calls"] == [{"name": "search_kb", "arguments": {"query": "RAG"}}]


def test_chat_with_tools_no_calls(monkeypatch):
    class Resp:
        def raise_for_status(self): pass

        def json(self):
            return {"choices": [{"message": {"content": "直接回答"}}]}

    monkeypatch.setattr(llm, "_openai_base_url", lambda: "https://x/v1")
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: Resp())
    out = llm.chat_with_tools([{"role": "user", "content": "q"}], [])
    assert out == {"tool_calls": [], "content": "直接回答"}


def test_llm_config_endpoints(client, monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "CONFIG_PATH", tmp_path / "cfg.json")
    r = client.put("/llm/config", json={"base_url": "https://api.x/v1",
                                        "api_key": "k", "model": "m"})
    assert r.status_code == 200
    data = client.get("/llm/config").json()
    assert data["base_url"] == "https://api.x/v1"
    assert data["model"] == "m"
    assert data["api_key"] == "k"


def test_llm_info_has_vision_and_tools(client):
    r = client.get("/llm/info")
    assert r.status_code == 200
    assert "provider" in r.json()
