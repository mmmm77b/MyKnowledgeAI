"""多模型接入（OpenAI 兼容）的测试：用假 requests.post，不联网。"""

import pytest

from backend import llm


def test_llm_info_default_ollama(monkeypatch):
    monkeypatch.delenv("MKAI_LLM_BASE_URL", raising=False)
    info = llm.llm_info()
    assert info["provider"] == "ollama"
    assert info["model"] == llm.CHAT_MODEL


def test_llm_info_openai_compatible(monkeypatch):
    monkeypatch.setenv("MKAI_LLM_BASE_URL", "https://api.deepseek.com/v1/")
    monkeypatch.setenv("MKAI_LLM_MODEL", "deepseek-chat")
    info = llm.llm_info()
    assert info["provider"] == "openai-compatible"
    assert info["base_url"] == "https://api.deepseek.com/v1"
    assert info["model"] == "deepseek-chat"


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_chat_with_llm_uses_openai_when_env(monkeypatch):
    monkeypatch.setenv("MKAI_LLM_BASE_URL", "http://x/v1")
    monkeypatch.setenv("MKAI_LLM_MODEL", "m1")
    monkeypatch.setenv("MKAI_LLM_API_KEY", "sk-test")

    captured = {}

    def fake_post(url, **kw):
        captured["url"] = url
        captured["kw"] = kw
        return _FakeResp({"choices": [{"message": {"content": "hi"}}]})

    monkeypatch.setattr(llm.requests, "post", fake_post)

    assert llm.chat_with_llm("hello") == "hi"
    assert captured["url"].endswith("/chat/completions")
    assert captured["kw"]["json"]["model"] == "m1"
    assert captured["kw"]["headers"]["Authorization"] == "Bearer sk-test"


def test_chat_with_llm_still_ollama_by_default(monkeypatch):
    monkeypatch.delenv("MKAI_LLM_BASE_URL", raising=False)

    captured = {}

    def fake_post(url, **kw):
        captured["url"] = url
        return _FakeResp({"message": {"content": "ollama hi"}})

    monkeypatch.setattr(llm.requests, "post", fake_post)

    assert llm.chat_with_llm("hello") == "ollama hi"
    assert captured["url"].endswith("/api/chat")


def test_chat_with_llm_timeout_override(monkeypatch):
    """timeout 参数可覆盖默认 300 秒（rerank 等短任务用）。"""
    monkeypatch.delenv("MKAI_LLM_BASE_URL", raising=False)
    captured = {}

    def fake_post(url, **kw):
        captured["timeout"] = kw.get("timeout")
        return _FakeResp({"message": {"content": "ok"}})

    monkeypatch.setattr(llm.requests, "post", fake_post)
    assert llm.chat_with_llm("hi", think=False, timeout=20) == "ok"
    assert captured["timeout"] == 20

    assert llm.chat_with_llm("hi") == "ok"
    assert captured["timeout"] == 300

    monkeypatch.setenv("MKAI_LLM_BASE_URL", "http://x/v1")
    captured.clear()
    monkeypatch.setattr(llm.requests, "post", lambda url, **kw: (
        captured.update(timeout=kw.get("timeout")) or
        _FakeResp({"choices": [{"message": {"content": "ok2"}}]})))
    assert llm.chat_with_llm("hi", timeout=9) == "ok2"
    assert captured["timeout"] == 9


class _FakeStreamResp:
    """context manager + iter_lines（模拟 SSE）。"""

    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        for l in self._lines:
            yield l


def test_chat_with_llm_stream_openai(monkeypatch):
    monkeypatch.setenv("MKAI_LLM_BASE_URL", "http://x/v1")
    monkeypatch.setenv("MKAI_LLM_MODEL", "m1")

    lines = [
        b'data: {"choices": [{"delta": {"content": "Hel"}}]}',
        b'data: {"choices": [{"delta": {"content": "lo"}}]}',
        b"data: [DONE]",
    ]
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: _FakeStreamResp(lines))

    assert "".join(llm.chat_with_llm_stream("hi")) == "Hello"
