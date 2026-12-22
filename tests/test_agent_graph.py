"""LangGraph 版 ReAct agent 的测试（不调真模型）。"""

from backend import agent


def test_build_graph_returns_compiled_app(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    g = agent.build_graph(3)
    assert hasattr(g, "invoke")


def test_graph_final_answer_first_call(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    monkeypatch.setattr(agent, "chat_with_messages",
                        lambda msgs: "Final Answer: 直接回答")
    out = agent.run_agent("q")
    assert out["answer"] == "直接回答"
    assert out["steps"][-1] == {"type": "final", "text": "直接回答"}


def test_graph_tool_then_final(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    monkeypatch.setattr(agent, "hybrid_search",
                        lambda q, top_k=3, user_id=None, use_rerank=False: [{"content": "片段A"}])

    def fake(msgs):
        if "Observation:" in msgs[-1]["content"]:
            return "Final Answer: 有片段"
        return 'Thought: 查\nAction: search_kb\nAction Input: {"query": "x"}'

    monkeypatch.setattr(agent, "chat_with_messages", fake)
    out = agent.run_agent("q")
    assert out["answer"] == "有片段"
    assert [s["type"] for s in out["steps"]] == ["tool", "final"]
    assert out["steps"][0]["tool"] == "search_kb"


def test_graph_unparseable_then_retry(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    seq = ["这里完全不符合格式", "Final Answer: 第二次对了"]
    it = iter(seq)
    monkeypatch.setattr(agent, "chat_with_messages", lambda msgs: next(it))
    out = agent.run_agent("q")
    assert out["answer"] == "第二次对了"
    assert out["steps"][0]["type"] == "retry"


def test_graph_bad_tool_then_final(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    seq = ['Action: nope\nAction Input: {"query": "x"}', "Final Answer: 换了个说法"]
    it = iter(seq)
    monkeypatch.setattr(agent, "chat_with_messages", lambda msgs: next(it))
    out = agent.run_agent("q")
    assert out["steps"][0]["type"] == "bad_tool"
    assert out["answer"] == "换了个说法"


def test_graph_respects_max_steps(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    calls = {"n": 0}

    def fake(msgs):
        calls["n"] += 1
        return 'Thought: 查\nAction: search_kb\nAction Input: {"query": "x"}'

    monkeypatch.setattr(agent, "chat_with_messages", fake)
    monkeypatch.setattr(agent, "hybrid_search",
                        lambda q, top_k=3, user_id=None, use_rerank=False: [{"content": "c"}])
    out = agent.run_agent("q", max_steps=2)
    assert calls["n"] == 2
    assert "限定步骤" in out["answer"]


def test_graph_model_error_returns_message(monkeypatch):
    monkeypatch.setattr(agent, "chat_with_tools", lambda *a, **k: None)
    def boom(msgs):
        raise RuntimeError("ollama down")
    monkeypatch.setattr(agent, "chat_with_messages", boom)
    out = agent.run_agent("q")
    assert "调用模型失败" in out["answer"]


def test_graph_function_calling_tool_then_final(monkeypatch):
    """function calling 路径：模型用 tool_calls 调 search_kb，拿到结果后直接回答。"""
    monkeypatch.setattr(agent, "hybrid_search",
                        lambda q, top_k=3, user_id=None, use_rerank=False: [{"content": "片段A"}])
    seq = iter([
        {"tool_calls": [{"name": "search_kb", "arguments": {"query": "x"}}], "content": ""},
        {"tool_calls": [], "content": "有片段"},
    ])
    monkeypatch.setattr(agent, "chat_with_tools", lambda msgs, tools: next(seq))
    out = agent.run_agent("q")
    assert out["answer"] == "有片段"
    assert [s["type"] for s in out["steps"]] == ["tool", "final"]
    assert out["steps"][0]["tool"] == "search_kb"


def test_graph_function_calling_direct_answer(monkeypatch):
    """function calling 路径：模型不调工具直接回答。"""
    monkeypatch.setattr(agent, "chat_with_tools",
                        lambda msgs, tools: {"tool_calls": [], "content": "直接回答"})
    out = agent.run_agent("q")
    assert out["answer"] == "直接回答"


def test_read_tool_retries_once_on_error_then_succeeds(monkeypatch):
    from backend.tools import Tool, param_schema

    calls = {"n": 0}

    def fn(args):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary")
        return "ok result"

    tool = Tool(name="flaky", desc="d", schema=param_schema("query"), fn=fn)
    monkeypatch.setitem(agent.TOOLS, "flaky", tool)
    monkeypatch.setattr(agent, "_requires_approval", lambda name, tool: False)

    out = agent._node_run_tool({"action": "flaky", "args": {"query": "x"},
                                "raw": "raw", "step": 1})

    assert calls["n"] == 2
    assert "ok result" in out["messages"][1]["content"]
    assert out["steps"][0]["retries"] == 1
    assert "failed" not in out["steps"][0]


def test_read_tool_reports_failure_after_retry(monkeypatch):
    from backend.tools import Tool, param_schema

    calls = {"n": 0}

    def fn(args):
        calls["n"] += 1
        raise RuntimeError("still broken")

    tool = Tool(name="bad", desc="d", schema=param_schema("query"), fn=fn)
    monkeypatch.setitem(agent.TOOLS, "bad", tool)
    monkeypatch.setattr(agent, "_requires_approval", lambda name, tool: False)

    out = agent._node_run_tool({"action": "bad", "args": {"query": "x"},
                                "raw": "raw", "step": 1})

    assert calls["n"] == 2
    content = out["messages"][1]["content"]
    assert "已重试 1 次" in content and "请根据错误调整参数" in content
    assert out["steps"][0]["failed"] is True
    assert out["steps"][0]["retries"] == 1


def test_write_tool_not_retried_on_error(monkeypatch):
    from backend.tools import Tool, param_schema

    calls = {"n": 0}

    def fn(args):
        calls["n"] += 1
        raise RuntimeError("boom")

    tool = Tool(name="w", desc="d", schema=param_schema("query"), fn=fn, risk="write")
    monkeypatch.setitem(agent.TOOLS, "w", tool)
    monkeypatch.setattr(agent, "_requires_approval", lambda name, tool: False)

    out = agent._node_run_tool({"action": "w", "args": {"query": "x"},
                                "raw": "raw", "step": 1})

    assert calls["n"] == 1
    assert out["steps"][0]["failed"] is True
    assert out["steps"][0].get("retries", 0) == 0
    assert "请根据错误调整参数" in out["messages"][1]["content"]


def test_invoke_missing_tool_marks_failed():
    observation, retries, failed = agent._invoke_tool("nope", {})
    assert "不存在" in observation and retries == 0 and failed is True


def test_parse_plan_json_and_fallback():
    assert agent._parse_plan('```json\n{"plan": ["步骤一", "步骤二"]}\n```') == ["步骤一", "步骤二"]
    assert agent._parse_plan("1. 查知识库\n2. 整理答案") == ["查知识库", "整理答案"]
    assert agent._parse_plan("") == []


def test_run_agent_with_plan_prepends_plan_step(monkeypatch):
    captured = {}
    monkeypatch.setattr(agent, "plan_task", lambda q, tools_help=None: ["搜知识库", "总结回答"])

    def fake_fc(msgs, tools):
        captured["messages"] = msgs
        return {"tool_calls": [], "content": "按计划完成"}

    monkeypatch.setattr(agent, "chat_with_tools", fake_fc)
    out = agent.run_agent("复杂问题", with_plan=True)

    assert out["answer"] == "按计划完成"
    assert out["plan"] == ["搜知识库", "总结回答"]
    assert out["steps"][0] == {"type": "plan", "steps": ["搜知识库", "总结回答"]}
    assert "搜知识库" in captured["messages"][-1]["content"]


def test_run_agent_with_plan_failure_falls_back_cleanly(monkeypatch):
    monkeypatch.setattr(agent, "plan_task", lambda q, tools_help=None: [])
    monkeypatch.setattr(agent, "chat_with_tools",
                        lambda msgs, tools: {"tool_calls": [], "content": "直接完成"})
    out = agent.run_agent("q", with_plan=True)
    assert out["answer"] == "直接完成"
    assert out["plan"] == []
    assert out["steps"] == [{"type": "final", "text": "直接完成"}]


def test_build_resume_history_summarizes_plan_tools_and_answer():
    run = {
        "question": "分析 RAG 和微调",
        "answer": "建议优先 RAG",
        "steps": [
            {"type": "plan", "steps": ["查资料", "给建议"]},
            {"type": "tool", "tool": "search_kb", "input": "RAG",
             "observation": "RAG 是检索增强"},
            {"type": "final", "text": "建议优先 RAG"},
        ],
    }
    history = agent.build_resume_history(run)
    assert [m["role"] for m in history] == ["user", "assistant"]
    text = history[0]["content"]
    assert "上一轮任务：分析 RAG 和微调" in text
    assert "执行计划：查资料；给建议" in text
    assert "search_kb(RAG)" in text and "RAG 是检索增强" in text
    assert "上一轮结论：建议优先 RAG" in text


def test_build_resume_history_handles_empty_steps():
    history = agent.build_resume_history({"question": "q", "answer": "", "steps": []})
    assert "（上一轮没有记录到计划或工具步骤）" in history[0]["content"]
    assert "（无）" in history[0]["content"]
