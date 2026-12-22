"""工具抽象（Tool 注册表）：内置工具和 MCP 工具走同一套。

之前：agent.TOOLS 是 (描述, 参数名, 函数) 三元组，MCP_TOOLS 是另一种 dict 形状。
现在：统一成一个 Tool 对象（name / desc / schema / fn / source / risk / needs_confirm / preview）。

- schema 是 JSON Schema（给未来 function-calling、MCP 互通、UI 展示用）
- source："builtin" 或 "mcp:<server>"
- risk："read"（只读，默认）/ "write"（写操作）/ "destructive"（破坏性操作）
  写操作与破坏性操作 needs_confirm 恒为 True：模型只能提出操作，执行前需用户确认
- preview(args) → 人类可读的操作摘要（确认卡片展示用）；不传则退回参数 JSON
- 提供 registry：register / get / names / prompt_lines / is_write / by_risk

用法：
    from backend.tools import Tool, builtin_tool, write_tool
    t = builtin_tool("search_kb", "在本地知识库检索相关片段", "query", fn)
    t.name; t.schema  # {"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}
"""

import json
from dataclasses import dataclass, field
from typing import Any, Callable

RISK_LEVELS = ("read", "write", "destructive")


@dataclass
class Tool:
    name: str
    desc: str
    schema: dict
    # 统一签名：fn(args: dict) -> str。内置工具用 adapter 包一下就行。
    fn: Callable[[dict], str]
    source: str = "builtin"
    risk: str = "read"
    needs_confirm: bool = False
    # 给用户看的人类可读预览（写操作确认卡片用）：preview(args) -> str
    preview: Callable[[dict], str] | None = None
    idempotent: bool = True

    def __post_init__(self):
        if self.risk not in RISK_LEVELS:
            raise ValueError(f"risk 必须是 {RISK_LEVELS} 之一：{self.risk}")
        # 写操作 / 破坏性操作强制需要用户确认，不允许通过构造参数关掉
        if self.risk != "read":
            self.needs_confirm = True

    @property
    def is_write(self):
        return self.risk != "read"

    def preview_text(self, args):
        """人类可读的操作摘要；预览函数异常时退回参数 JSON，绝不抛错。"""
        args = args or {}
        if self.preview is not None:
            try:
                text = str(self.preview(args) or "").strip()
                if text:
                    return text
            except Exception:
                pass
        try:
            detail = json.dumps(args, ensure_ascii=False)
        except Exception:
            detail = str(args)
        return f"{self.name}({detail[:160]})"

    def prompt_line(self):
        """一行说明（给 SYSTEM_PROMPT 的「可用工具」段用）。"""
        suffix = ""
        if self.risk == "destructive":
            suffix = "（破坏性写操作，执行前需用户确认）"
        elif self.risk == "write":
            suffix = "（写操作，执行前需用户确认）"
        return f"- {self.name}: {self.desc}（参数：JSON 对象）{suffix}"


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


def write_tool(name, desc, schema, fn, preview=None, risk="write", idempotent=True):
    """构造写工具：risk=write/destructive，needs_confirm 恒为 True（见 Tool.__post_init__）。"""
    return Tool(name=name, desc=desc, schema=schema, fn=fn, source="builtin",
                risk=risk, needs_confirm=True, preview=preview, idempotent=idempotent)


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

    def by_risk(self, risk):
        return [t for t in self._tools.values() if t.risk == risk]

    def is_write(self, name):
        tool = self._tools.get(name)
        return bool(tool and tool.is_write)

    def write_tools(self):
        return [t for t in self._tools.values() if t.is_write]

    def prompt_lines(self):
        return [t.prompt_line() for t in self._tools.values()]

    def remove_source(self, source_prefix):
        """移除某来源的工具（MCP refresh 用）。"""
        for n in [n for n, t in self._tools.items() if t.source.startswith(source_prefix)]:
            self._tools.pop(n, None)
