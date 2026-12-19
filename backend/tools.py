"""工具抽象（Tool 注册表）：内置工具和 MCP 工具走同一套。

之前：agent.TOOLS 是 (描述, 参数名, 函数) 三元组，MCP_TOOLS 是另一种 dict 形状。
现在：统一成一个 Tool 对象（name / desc / schema / fn / source）。

- schema 是 JSON Schema（给未来 function-calling、MCP 互通、UI 展示用）
- source："builtin" 或 "mcp:<server>"
- 提供 registry：register / get / names / prompt_lines

用法：
    from backend.tools import Tool, builtin_tool
    t = builtin_tool("search_kb", "在本地知识库检索相关片段", "query", fn)
    t.name; t.schema  # {"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}
"""

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Tool:
    name: str
    desc: str
    schema: dict
    # 统一签名：fn(args: dict) -> str。内置工具用 adapter 包一下就行。
    fn: Callable[[dict], str]
    source: str = "builtin"

    def prompt_line(self):
        """一行说明（给 SYSTEM_PROMPT 的「可用工具」段用）。"""
        return f"- {self.name}: {self.desc}（参数：JSON 对象）"


def param_schema(*params):
    """单参数 / 多参数 JSON Schema helper。

    param_schema("query") → {"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}
    param_schema("a", "b") → ...
    """
    props = {p: {"type": "string"} for p in params}
    return {"type": "object", "properties": props, "required": list(params)}


def builtin_tool(name, desc, param_name, fn, schema=None):
    """把一个「单参数 fn(arg_value) -> str」包装成 Tool。"""
    sch = schema or param_schema(param_name)

    def _fn(args):
        return fn((args or {}).get(param_name, ""))

    return Tool(name=name, desc=desc, schema=sch, fn=_fn, source="builtin")


@dataclass
class ToolRegistry:
    """名字 → Tool。内置 + MCP 工具都放进来。"""
    _tools: dict = field(default_factory=dict)

    def register(self, tool):
        self._tools[tool.name] = tool
        return tool

    def get(self, name):
        return self._tools.get(name)

    def names(self):
        return list(self._tools)

    def all(self):
        return list(self._tools.values())

    def by_source(self, source):
        return [t for t in self._tools.values() if t.source == source]

    def prompt_lines(self):
        return [t.prompt_line() for t in self._tools.values()]

    def remove_source(self, source_prefix):
        """移除某来源的工具（MCP refresh 用）。"""
        for n in [n for n, t in self._tools.items() if t.source.startswith(source_prefix)]:
            self._tools.pop(n, None)
