"""MCP Client（可选）：把外部 MCP server 的工具接进 ReAct Agent。

配置：data/mcp_servers.json —— 一个 list（或 {"servers": [...]}）：
    [{"name": "filesystem", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."], "enabled": true}]

也可以用环境变量 MKAI_MCP_SERVERS（JSON 字符串）临时覆盖。

用法（agent.py 里）：
    from backend import mcp_client
    for t in mcp_client.list_tools_sync(server):
        ...  注册成 "mcp__{server}__{tool}"
    mcp_client.call_tool_sync(server, tool, {"path": "..."})

依赖：官方 mcp SDK（mcp 2.x：mcp.client.stdio / mcp.client.session.ClientSession）。
没装 mcp → 这些函数静默返回 []（不会让 backend 起不来）。
"""

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
from backend.database import DATA_DIR
CONFIG_PATH = DATA_DIR / "mcp_servers.json"

# 一次调用的超时（秒）；stdio 起子进程比较慢，给 30s
_TIMEOUT = 30


# ---------------------------------------------------------------- 配置

def _safe_list(value):
    """配置既支持 list 也支持 {"servers": [...]}。"""
    if isinstance(value, dict):
        return value.get("servers", []) or []
    if isinstance(value, list):
        return value
    return []


def load_config():
    """读 MCP server 配置。环境变量 MKAI_MCP_SERVERS 优先。"""
    env = os.environ.get("MKAI_MCP_SERVERS", "").strip()
    if env:
        try:
            return _safe_list(json.loads(env))
        except Exception:
            return []
    if not CONFIG_PATH.exists():
        return []
    try:
        return _safe_list(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except Exception:
        return []


def save_config(servers):
    """写配置文件（幂等：自动建目录）。"""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps({"servers": list(servers)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def enabled_servers():
    """只取 enabled 的（没写 enabled 视为 true）。"""
    return [s for s in load_config() if s.get("enabled", True)]


def get_server(name):
    for s in enabled_servers():
        if s.get("name") == name:
            return s
    return None


def _has_sdk():
    try:
        import mcp  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- 异步调用

# 子进程只传最小环境变量白名单（防止 MCP 子进程继承 MKAI_AUTH_SECRET / LLM API key 等密钥）。
# 需要额外变量的 server 在配置里显式写 env。
SAFE_ENV_KEYS = (
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "SystemRoot",
    "TEMP", "TMP", "LANG", "LC_ALL", "COMSPEC",
)


def _server_params(server):
    """把一个 server 配置 → StdioServerParameters。"""
    from mcp.client.stdio import StdioServerParameters

    env = {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}
    if server.get("env"):
        env.update({k: str(v) for k, v in server["env"].items()})
    return StdioServerParameters(
        command=server["command"],
        args=list(server.get("args") or []),
        env=env,
        cwd=server.get("cwd") or None,
    )


async def _list_tools_async(server):
    """连接 server → initialize → list_tools → 返回 [{name, description, input_schema}]。"""
    import anyio
    from mcp.client.session import ClientSession
    from mcp.client.stdio import stdio_client

    out = []
    with anyio.fail_after(_TIMEOUT):
        async with stdio_client(_server_params(server)) as (r, w):
            async with ClientSession(r, w) as session:
                await session.initialize()
                res = await session.list_tools()
                for t in (getattr(res, "tools", None) or []):
                    out.append({
                        "name": t.name,
                        "description": t.description or "",
                        "input_schema": getattr(t, "inputSchema", {}) or {},
                    })
    return out


async def _call_tool_async(server, tool_name, arguments):
    """调一个 tool → 返回纯文本（拼 content 里的 text 段）。"""
    import anyio
    from mcp.client.session import ClientSession
    from mcp.client.stdio import stdio_client

    with anyio.fail_after(_TIMEOUT):
        async with stdio_client(_server_params(server)) as (r, w):
            async with ClientSession(r, w) as session:
                await session.initialize()
                res = await session.call_tool(tool_name, arguments or {})
                parts = []
                for c in (getattr(res, "content", None) or []):
                    text = getattr(c, "text", None)
                    if text is not None:
                        parts.append(text)
                if not parts:
                    return str(res)
                return "\n".join(parts)


# ---------------------------------------------------------------- 同步入口（agent 用）

def list_tools_sync(server_or_name):
    """列工具（同步）。出错返回 []（不抛）。"""
    if isinstance(server_or_name, str):
        server = get_server(server_or_name)
    else:
        server = server_or_name
    if not server or not server.get("command"):
        return []
    if not _has_sdk():
        return []
    try:
        import anyio
        return anyio.run(_list_tools_async, server)
    except Exception as exc:
        print(f"[mcp] {server.get('name')} list_tools 失败：{exc}")
        return []


def call_tool_sync(server_name, tool_name, arguments=None):
    """调工具（同步）。出错返回一句可读的报错文本（不抛，交给 agent 当 Observation）。"""
    server = get_server(server_name)
    if not server:
        return f"MCP server {server_name} 不存在或未启用"
    if not _has_sdk():
        return "MCP SDK 未安装"
    try:
        import anyio
        return anyio.run(_call_tool_async, server, tool_name, arguments or {})
    except Exception as exc:
        return f"MCP 工具 {tool_name} 调用出错：{type(exc).__name__}: {exc}"


def list_all_tools():
    """所有 enabled server 的全部工具，返回 [{server, name, description, input_schema}...]。

    server 配置可带 "allowed_tools": ["read_file", ...] → 只暴露白名单里的工具
    （风险点：MCP 工具安全——默认全暴露，配了白名单就只放行这些）。
    """
    out = []
    for server in enabled_servers():
        if not server.get("name"):
            continue
        allowed = server.get("allowed_tools")
        for t in list_tools_sync(server):
            if allowed is not None and t.get("name") not in allowed:
                continue
            out.append({"server": server["name"], **t})
    return out
