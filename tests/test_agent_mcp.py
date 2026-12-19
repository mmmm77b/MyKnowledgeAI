"""agent 的 MCP 工具接入测试（不连真 MCP，不调真模型）。"""

from backend import agent


def test_mcp_tools_empty_by_default(monkeypatch):
    monkeypatch.setattr(agent, "MCP_TOOLS", {})
    assert agent._all_tool_names() == list(agent.TOOLS)


def test_refresh_mcp_tools_registers(monkeypatch):
    from backend import mcp_client

    monkeypatch.setattr(mcp_client, "list_all_tools", lambda: [
        {"server": "fs", "name": "read_file", "description": "读文件",
         "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}},
    ])
    monkeypatch.setattr(agent, "MCP_TOOLS", {})
    n = agent.refresh_mcp_tools()
    assert n == 1
    assert "mcp__fs__read_file" in agent.MCP_TOOLS
    assert agent.MCP_TOOLS["mcp__fs__read_file"]["server"] == "fs"
    assert agent.MCP_TOOLS["mcp__fs__read_file"]["tool"] == "read_file"


def test_tools_help_includes_mcp(monkeypatch):
    monkeypatch.setattr(agent, "MCP_TOOLS", {
        "mcp__fs__read_file": {"server": "fs", "tool": "read_file",
                               "desc": "读文件", "input_schema": {"type": "object"}},
    })
    help_text = agent._tools_help()
    assert "mcp__fs__read_file" in help_text
    assert "读文件" in help_text


def test_run_agent_dispatches_mcp_tool(monkeypatch):
    """模拟模型先调 MCP 工具，再给 Final Answer。"""
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {
        "mcp__fs__read_file": {"server": "fs", "tool": "read_file",
                               "desc": "读文件", "input_schema": {}},
    })
    monkeypatch.setattr(agent, "chat_with_messages", lambda msgs: (
        'Thought: 读文件\nAction: mcp__fs__read_file\nAction Input: {"path": "a.txt"}'
        if "Observation:" not in msgs[-1]["content"] else "Final Answer: 读完了"
    ))
    calls = {}

    def fake_call(server, tool, args):
        calls["ok"] = (server, tool, args)
        return "file content"

    from backend import mcp_client
    monkeypatch.setattr(mcp_client, "call_tool_sync", fake_call)

    out = agent.run_agent("读一下 a.txt")
    assert calls["ok"] == ("fs", "read_file", {"path": "a.txt"})
    assert out["answer"] == "读完了"
    assert any(s.get("type") == "tool" and s.get("tool") == "mcp__fs__read_file"
               for s in out["steps"])
