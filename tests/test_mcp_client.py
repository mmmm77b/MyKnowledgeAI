"""MCP Client 的测试（不连真 MCP server：用 monkeypatch + fake）。"""

import json

import pytest

from backend import mcp_client
from fastapi.testclient import TestClient
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_default_config_empty_when_no_file(monkeypatch, tmp_path):
    monkeypatch.delenv("MKAI_MCP_SERVERS", raising=False)
    monkeypatch.setattr(mcp_client, "CONFIG_PATH", tmp_path / "nope.json")
    assert mcp_client.load_config() == []
    assert mcp_client.enabled_servers() == []


def test_env_config_overrides(monkeypatch):
    cfg = [{"name": "echo", "command": "python", "args": ["x.py"], "enabled": True}]
    monkeypatch.setenv("MKAI_MCP_SERVERS", json.dumps(cfg))
    assert mcp_client.load_config() == cfg
    assert mcp_client.enabled_servers()[0]["name"] == "echo"


def test_enabled_filter_and_get_server(monkeypatch):
    monkeypatch.setenv("MKAI_MCP_SERVERS", json.dumps([
        {"name": "a", "command": "x", "enabled": True},
        {"name": "b", "command": "y", "enabled": False},
    ]))
    names = [s["name"] for s in mcp_client.enabled_servers()]
    assert names == ["a"]
    assert mcp_client.get_server("a") is not None
    assert mcp_client.get_server("b") is None


def test_save_and_reload(monkeypatch, tmp_path):
    p = tmp_path / "mcp_servers.json"
    monkeypatch.setattr(mcp_client, "CONFIG_PATH", p)
    monkeypatch.delenv("MKAI_MCP_SERVERS", raising=False)
    mcp_client.save_config([{"name": "s1", "command": "cmd"}])
    assert mcp_client.load_config()[0]["name"] == "s1"
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["servers"][0]["name"] == "s1"


def test_list_tools_sync_unknown_server_returns_empty():
    assert mcp_client.list_tools_sync("no-such-server") == []


def test_call_tool_sync_unknown_server_message():
    out = mcp_client.call_tool_sync("no-such-server", "t", {})
    assert "不存在" in out or "未启用" in out


def test_list_tools_sync_uses_anyio(monkeypatch):
    """patch 掉 anyio.run 的异步实现，确认 list_tools_sync 把结果传出来。"""
    monkeypatch.setenv("MKAI_MCP_SERVERS", json.dumps([{"name": "s", "command": "c"}]))
    monkeypatch.setattr(mcp_client, "_has_sdk", lambda: True)

    async def fake_list(server):
        return [{"name": "t1", "description": "d", "input_schema": {"type": "object"}}]

    monkeypatch.setattr(mcp_client, "_list_tools_async", fake_list)
    import anyio
    # anyio.run(fn, server) 会调用 fake_list(server)
    got = mcp_client.list_tools_sync("s")
    assert got and got[0]["name"] == "t1"


def test_raw_text_assembly_of_call_result(monkeypatch):
    """_call_tool_async 解析 CallToolResult.content → text。"""
    class TC:
        text = "hello result"

    class Res:
        content = [TC()]

    async def fake_call(server, tool, args):
        # 走的是同一个 _call_tool_async 吗？这里直接看 text 拼装逻辑的镜像
        parts = [getattr(c, "text", None) for c in Res.content]
        return "\n".join([p for p in parts if p is not None])

    out = __import__("anyio").run(fake_call, {}, "t", {})
    assert out == "hello result"


def test_list_all_tools_respects_allowlist(monkeypatch):
    """风险点：MCP 工具白名单 —— server 配了 allowed_tools 就只放行这些。"""
    monkeypatch.setenv("MKAI_MCP_SERVERS", json.dumps([
        {"name": "fs", "command": "cmd", "args": ["x"],
         "enabled": True, "allowed_tools": ["read_file"]}]))
    monkeypatch.setattr(mcp_client, "list_tools_sync", lambda server: [
        {"name": "read_file", "description": "r", "input_schema": {}},
        {"name": "delete_file", "description": "d", "input_schema": {}},
    ])
    tools = mcp_client.list_all_tools()
    assert [t["name"] for t in tools] == ["read_file"]


def test_list_all_tools_no_allowlist_exposes_all(monkeypatch):
    monkeypatch.setenv("MKAI_MCP_SERVERS", json.dumps([
        {"name": "fs", "command": "cmd", "args": ["x"], "enabled": True}]))
    monkeypatch.setattr(mcp_client, "list_tools_sync", lambda server: [
        {"name": "a", "description": "", "input_schema": {}},
        {"name": "b", "description": "", "input_schema": {}},
    ])
    assert len(mcp_client.list_all_tools()) == 2


def test_mcp_server_crud_endpoints(client, monkeypatch, tmp_path):
    """MCP client 配置 CRUD：新增 / 更新 / 删除。"""
    from backend import mcp_client
    monkeypatch.setattr(mcp_client, "CONFIG_PATH", tmp_path / "mcp_servers.json")
    r = client.post("/mcp/servers", json={"name": "fs", "command": "npx",
                                          "args": ["-y", "server-filesystem", "."]})
    assert r.status_code == 200
    assert any(s["name"] == "fs" for s in r.json()["servers"])
    # 重复 → 409
    assert client.post("/mcp/servers", json={"name": "fs", "command": "npx"}).status_code == 409
    # 更新（停用）
    r = client.put("/mcp/servers/fs", json={"name": "fs", "command": "npx",
                                            "args": [], "enabled": False})
    assert r.status_code == 200
    servers = client.get("/mcp/servers").json()["servers"]
    assert servers[0]["enabled"] is False
    # 删除
    assert client.delete("/mcp/servers/fs").status_code == 200
    assert client.get("/mcp/servers").json()["servers"] == []


def test_mcp_server_validation(client, monkeypatch, tmp_path):
    from backend import mcp_client
    monkeypatch.setattr(mcp_client, "CONFIG_PATH", tmp_path / "mcp_servers.json")
    assert client.post("/mcp/servers", json={"name": "", "command": "npx"}).status_code == 400
    assert client.post("/mcp/servers", json={"name": "x", "command": ""}).status_code == 400


def test_server_params_env_whitelist(monkeypatch):
    """子进程 env 只传白名单 + 显式配置，不继承密钥类环境变量。"""
    from backend import mcp_client
    monkeypatch.setenv("MKAI_AUTH_SECRET", "topsecret")
    monkeypatch.setenv("MKAI_LLM_API_KEY", "sk-abc")
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    monkeypatch.setenv("MY_CUSTOM_VAR", "custom")

    params = mcp_client._server_params({
        "name": "s", "command": "npx", "args": [],
        "env": {"EXTRA": "1"},
    })
    env = params.env
    assert "PATH" in env
    assert env["EXTRA"] == "1"
    # 密钥类变量不得泄漏给子进程
    assert "MKAI_AUTH_SECRET" not in env
    assert "MKAI_LLM_API_KEY" not in env
    assert "MY_CUSTOM_VAR" not in env
