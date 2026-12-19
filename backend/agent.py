"""手写 ReAct Agent：思考 -> 行动 -> 观察，循环直到最终答案。

设计（简单能跑 + 预留升级）：
- 工具注册在 TOOLS 字典里，加工具只加一项（名字 + 描述 + 函数）。
- 用「提示词驱动」的 ReAct，不依赖模型原生 function calling，
  兼容性最好，也最容易讲清原理。
- run_agent() 是唯一入口；以后换成 LangGraph 的 StateGraph，
  只重写内部循环，main.py 的调用处不变。

安全边界：max_steps 防无限循环；工具异常会被捕获转成 Observation，
不会让整个 agent 崩掉。
"""

import contextvars
import json
import re

from backend import extract as extract_text
from backend import hybrid_search
from backend.llm import chat_with_messages
from backend.logging_utils import get_logger

log = get_logger("agent")

MAX_STEPS = 5

# 当前 agent 调用的 user_id（多用户数据隔离用）—— run_agent 里 set
_CURRENT_USER = contextvars.ContextVar("agent_user_id", default=None)

# ---------------------------------------------------------------- 工具

def _tool_search_kb(query):
    """工具：检索本地知识库。"""
    results = hybrid_search(query, top_k=3, user_id=_CURRENT_USER.get())
    if not results:
        return "知识库里没有找到相关内容。"
    lines = [f"[{i + 1}] {r['content'][:200]}" for i, r in enumerate(results)]
    return "\n".join(lines)


def _tool_fetch_url(url):
    """工具：抓取网页正文。"""
    text, backend = extract_text.extract_article(url)
    return f"抓到正文（后端 {backend}，共 {len(text)} 字）：\n{text[:2000]}"


def _tool_summarize(text):
    """工具：概括一段文本。"""
    from backend.llm import chat_with_llm
    prompt = f"请用 100 字以内概括下面这段文字：\n\n{text[:3000]}"
    return chat_with_llm(prompt)


def _tool_web_search(query):
    """工具：联网搜索（DuckDuckGo）。"""
    from backend import web_search
    results = web_search.search(query, top_k=3)
    if not results:
        return "没有搜到结果（或网络不通）。"
    lines = []
    for i, r in enumerate(results):
        lines.append(f"[{i + 1}] {r.get('title', '')} - {r.get('url', '')}\n"
                     f"{(r.get('snippet') or '')[:200]}")
    return "\n".join(lines)


# 工具注册表：名字 -> (描述, 参数名, 函数)
TOOLS = {
    "search_kb": ("在本地知识库检索相关片段", "query", _tool_search_kb),
    "fetch_url": ("抓取某个网页的正文", "url", _tool_fetch_url),
    "summarize": ("概括一段文本", "text", _tool_summarize),
    "web_search": ("联网搜索网页（返回标题/链接/摘要）", "query", _tool_web_search),
}


# ---------------------------------------------------------------- MCP 工具（可选）
# 从 data/mcp_servers.json 里配置的外部 MCP server 拉工具，注册成
#   "mcp__{server}__{tool}" → {"server", "tool", "desc", "input_schema"}
# 调用时把 Action Input 的整个 dict 原样传给 MCP（可以多参数）。
# 没配置 MCP / 没装 mcp SDK → MCP_TOOLS 为空，一切照旧。

MCP_TOOLS = {}
_mcp_loaded = False


def refresh_mcp_tools():
    """（重新）拉一遍 MCP 工具表。失败静默。"""
    global _mcp_loaded
    _mcp_loaded = True
    try:
        from backend import mcp_client
        items = mcp_client.list_all_tools()
    except Exception as exc:
        log.warning("MCP 工具加载失败：%s", exc)
        return 0
    MCP_TOOLS.clear()
    for t in items:
        name = f"mcp__{t['server']}__{t['name']}"
        MCP_TOOLS[name] = {
            "server": t["server"],
            "tool": t["name"],
            "desc": t.get("description") or "(MCP 工具)",
            "input_schema": t.get("input_schema") or {},
        }
    return len(MCP_TOOLS)


def _all_tool_names():
    return list(TOOLS) + list(MCP_TOOLS)


def _tools_help():
    lines = []
    for name, (desc, arg, _fn) in TOOLS.items():
        lines.append(f"- {name}: {desc}（参数名 {arg}）")
    for name, info in MCP_TOOLS.items():
        schema = json.dumps(info.get("input_schema") or {}, ensure_ascii=False)[:300]
        lines.append(f"- {name}: {info['desc']}（参数：JSON 对象，schema {schema}）")
    return "\n".join(lines)


# ---------------------------------------------------------------- 提示词与解析

SYSTEM_PROMPT = """你是一个能使用工具的知识助手，请用「思考-行动-观察」的方式逐步解决问题。

可用工具：
{tools}

每一轮你只能输出下面两种格式之一：

1. 要调用工具时（一次只调一个）：
Thought: 你的思考
Action: 工具名
Action Input: {{"参数名": "值"}}

2. 得到最终答案时：
Final Answer: 你的最终回答

规则：
- 工具结果会以 Observation 返回给你，你再决定下一步。
- 尽量少调工具，尽快给出 Final Answer。
- 不要编造，工具没给你的信息就说明不知道。
"""


def _parse(text):
    """从模型输出里解析 Thought / Action / Action Input / Final Answer。"""
    text = text or ""
    final = re.search(r"Final Answer:\s*(.*)", text, re.S)
    if final:
        return {"final": final.group(1).strip()}

    action = re.search(r"Action:\s*(\S+)", text)
    thought = re.search(r"Thought:\s*(.*?)(?=\nAction:|\nFinal Answer:|$)", text, re.S)
    action_input = re.search(r"Action Input:\s*(\{.*?\})", text, re.S)

    if not action:
        return {"unparseable": text.strip()}

    tool_name = action.group(1).strip()
    args = {}
    if action_input:
        try:
            args = json.loads(action_input.group(1))
        except json.JSONDecodeError:
            args = {}

    return {
        "thought": (thought.group(1).strip() if thought else ""),
        "action": tool_name,
        "args": args,
    }


# ---------------------------------------------------------------- 主循环

def run_agent(question, max_steps=MAX_STEPS, history=None, user_id=None):
    """运行 ReAct agent，返回 dict：{answer, steps}。

    steps 记录每一步（thought/action/observation），方便调试和前端展示。
    user_id 给了 → search_kb 工具只搜该用户的文档。
    """
    _CURRENT_USER.set(user_id)

    # 每次跑之前拉一次 MCP 工具表（没配置 MCP → 空，几乎零成本）
    if not _mcp_loaded:
        refresh_mcp_tools()

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(tools=_tools_help())},
    ]
    if history:
        messages.extend(history)  # 多轮上下文（预留，复用 session_store 的历史）
    messages.append({"role": "user", "content": question})

    steps = []
    answer = None

    for step in range(max_steps):
        try:
            raw = chat_with_messages(messages)
        except Exception as exc:
            log.error("agent 调模型失败：%s", exc)
            answer = f"调用模型失败：{exc}"
            break

        parsed = _parse(raw)

        if "final" in parsed:
            answer = parsed["final"]
            steps.append({"type": "final", "text": answer})
            break

        if "unparseable" in parsed:
            # 模型没按格式输出，把它当观察喂回去，引导它重试
            messages.append({"role": "assistant", "content": raw})
            messages.append({
                "role": "user",
                "content": "你的输出格式不对，请按 Thought/Action 或 Final Answer 输出。",
            })
            steps.append({"type": "retry", "raw": raw[:200]})
            continue

        tool_name = parsed["action"]
        if tool_name in MCP_TOOLS:
            info = MCP_TOOLS[tool_name]
            try:
                from backend import mcp_client
                observation = mcp_client.call_tool_sync(
                    info["server"], info["tool"], parsed.get("args") or {}
                )
            except Exception as exc:
                observation = f"MCP 工具 {tool_name} 执行出错：{exc}"
            name_for_step = tool_name
            arg_for_step = json.dumps(parsed.get("args") or {}, ensure_ascii=False)
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": f"Observation: {observation}"})
            steps.append({
                "type": "tool",
                "tool": name_for_step,
                "input": arg_for_step[:200],
                "observation": observation[:300],
            })
            continue

        if tool_name not in TOOLS:
            messages.append({"role": "assistant", "content": raw})
            messages.append({
                "role": "user",
                "content": f"工具 {tool_name} 不存在，可用工具：{', '.join(_all_tool_names())}。",
            })
            steps.append({"type": "bad_tool", "tool": tool_name})
            continue

        desc, arg_name, fn = TOOLS[tool_name]
        arg_value = parsed["args"].get(arg_name, "")
        log.info("agent step %s：调用工具 %s(%s)", step + 1, tool_name, arg_value[:60])

        try:
            observation = fn(arg_value)
        except Exception as exc:
            observation = f"工具 {tool_name} 执行出错：{exc}"

        messages.append({"role": "assistant", "content": raw})
        messages.append({"role": "user", "content": f"Observation: {observation}"})
        steps.append({
            "type": "tool",
            "tool": tool_name,
            "input": str(arg_value)[:200],
            "observation": observation[:300],
        })

    if answer is None:
        answer = "抱歉，我在限定步骤内没能得出答案，请换个问法或补充信息。"

    return {"answer": answer, "steps": steps}


if __name__ == "__main__":
    import json as _json
    result = run_agent("知识库里讲了 RAG 吗？简要说明。")
    print(_json.dumps(result, ensure_ascii=False, indent=2))
