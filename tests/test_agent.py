"""ReAct Agent 的解析逻辑测试（不碰模型）。"""

from backend import agent


def test_parse_final_answer():
    parsed = agent._parse("Final Answer: 这是最终答案")
    assert parsed["final"] == "这是最终答案"


def test_parse_action_with_args():
    text = 'Thought: 需要先查知识库\nAction: search_kb\nAction Input: {"query": "RAG"}'
    parsed = agent._parse(text)
    assert parsed["action"] == "search_kb"
    assert parsed["args"] == {"query": "RAG"}
    assert parsed["thought"] == "需要先查知识库"


def test_parse_unparseable_output():
    parsed = agent._parse("随便说点完全不符合格式的话")
    assert "unparseable" in parsed


def test_parse_action_without_input():
    parsed = agent._parse("Action: summarize")
    assert parsed["action"] == "summarize"
    assert parsed["args"] == {}


def test_tools_registered():
    assert set(agent.TOOLS) == {
        "search_kb", "fetch_url", "summarize", "web_search", "remember",
        "save_note", "update_note_tags", "notify_user",
    }
    for name in ("save_note", "update_note_tags", "notify_user"):
        assert agent.TOOLS[name].risk == "write"
        assert agent.TOOLS[name].needs_confirm is True


def test_search_kb_import_is_callable():
    """回归：agent 里 `from backend import hybrid_search` 会把模块当函数调用。
    这里要求 agent.hybrid_search 必须是可调用的函数。"""
    assert callable(agent.hybrid_search)


def test_search_kb_tool_returns_numbered_lines(monkeypatch):
    monkeypatch.setattr(agent, "hybrid_search", lambda q, top_k=3, user_id=None, use_rerank=False: [
        {"content": "片段一" * 30, "score": 0.9}])
    monkeypatch.setattr(agent, "_CURRENT_USER", __import__("contextvars").ContextVar("x", default=0))
    out = agent._tool_search_kb("q")
    assert "[1]" in out and "片段一" in out


def test_search_kb_uses_relevance_gate_by_default(monkeypatch):
    """Agent 的知识库检索必须走和问答相同的相关性门控。"""
    captured = {}

    def fake(q, top_k=3, user_id=None, use_rerank=False):
        captured["use_rerank"] = use_rerank
        return []

    monkeypatch.setattr(agent, "hybrid_search", fake)
    monkeypatch.setattr(agent.app_settings, "use_rerank", lambda: True)
    out = agent._tool_search_kb("戚风蛋糕怎么烤不塌？")

    assert captured["use_rerank"] is True
    assert "没有找到相关内容" in out


def test_search_kb_respects_disabled_rerank(monkeypatch):
    captured = {}

    def fake(q, top_k=3, user_id=None, use_rerank=False):
        captured["use_rerank"] = use_rerank
        return [{"content": "片段"}]

    monkeypatch.setattr(agent, "hybrid_search", fake)
    monkeypatch.setattr(agent.app_settings, "use_rerank", lambda: False)

    agent._tool_search_kb("q")

    assert captured["use_rerank"] is False
