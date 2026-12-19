"""Tool 抽象层（backend/tools.py）的测试。"""

from backend import tools
from backend.tools import Tool, ToolRegistry, builtin_tool, param_schema


def test_param_schema():
    s = param_schema("query")
    assert s == {"type": "object", "properties": {"query": {"type": "string"}},
                 "required": ["query"]}


def test_builtin_tool_wraps_fn():
    t = builtin_tool("echo", "回显", "text", lambda x: "echo:" + x)
    assert t.name == "echo" and t.source == "builtin"
    assert t.fn({"text": "hi"}) == "echo:hi"
    assert t.fn({}) == "echo:"   # 缺参数不炸
    assert "echo" in t.prompt_line()


def test_registry_register_get_names():
    r = ToolRegistry()
    t = Tool(name="a", desc="d", schema={}, fn=lambda a: "")
    r.register(t)
    assert r.get("a") is t and r.names() == ["a"]
    assert r.get("nope") is None


def test_registry_by_source_and_remove():
    r = ToolRegistry()
    r.register(Tool("a", "d", {}, lambda a: "", source="builtin"))
    r.register(Tool("m1", "d", {}, lambda a: "", source="mcp:fs"))
    r.register(Tool("m2", "d", {}, lambda a: "", source="mcp:fs"))
    assert len(r.by_source("mcp:fs")) == 2
    r.remove_source("mcp:")
    assert r.names() == ["a"]


def test_agent_tools_are_tool_objects():
    from backend import agent
    for name in ("search_kb", "fetch_url", "summarize", "web_search"):
        t = agent.TOOLS[name]
        assert isinstance(t, tools.Tool)
        assert t.source == "builtin"
        assert "properties" in t.schema
