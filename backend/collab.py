"""多 Agent 协作：把复杂任务拆解给不同专业子 Agent，收集结果后统一汇总。

流程：
  1. decompose：LLM 把问题拆成 2-4 个子任务并指派角色（失败回退单任务）
  2. delegate：按顺序调用 agent.run_agent(role=...) 执行每个子任务
  3. synthesize：把各子任务结果交给 LLM 汇总成最终答案（失败回退拼接）

审批：子 Agent 挂起工具确认时，协作流程也挂起，检查点保留已完成结果与剩余任务；
    用户确认后 resume_collab_with_approval 继续未完成部分，再统一汇总。
"""

import json
import re

from backend import agent
from backend.llm import chat_with_llm
from backend.logging_utils import get_logger

log = get_logger("collab")

MAX_SUBTASKS = 4
MULTI_ROLE = "multi"
MULTI_LABEL = "多 Agent 协作"

COLLAB_PROMPT_TEMPLATE = """你是一个多 Agent 协作的任务调度器。请把用户任务拆解成 2 到 4 个互补的子任务，并给每个子任务指派最合适的专业角色。

可用角色：
{roles}

用户任务：{question}
{history}
要求：
1. 子任务之间分工明确，不要重复。
2. 每个子任务用一句话说清要做什么。
3. 只输出一个 JSON 对象，不要输出其他文字或代码块：
{{"tasks": [{{"role": "researcher", "task": "..."}}]}}
"""

SYNTH_PROMPT_TEMPLATE = """你是多 Agent 协作的汇总者。下面是各专业子 Agent 完成的子任务结果：

{results}

用户任务：{question}
{history}
请综合以上结果，给出完整、结构清晰的中文最终答案：
- 只依据子任务结果，不要编造没有出现的信息。
- 如果某个子任务没有完成或失败，明确说明缺口。
- 合并重复内容，突出结论与依据。
"""


def _history_text(history):
    """把多轮上下文整理成提示词片段（截断，避免过长）。"""
    if not history:
        return ""
    lines = []
    for msg in history[-6:]:
        role = "用户" if msg.get("role") == "user" else "助手"
        content = str(msg.get("content") or "").strip()
        if content:
            lines.append(f"{role}：{content[:500]}")
    if not lines:
        return ""
    return "\n对话上下文：\n" + "\n".join(lines)


def _extract_json(raw):
    """从模型输出里提取 JSON 对象；失败返回 None。"""
    if not raw:
        return None
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        try:
            data = json.loads(re.sub(r",\s*([}\]])", r"\1", text[start:end + 1]))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def parse_tasks(raw, question=""):
    """解析拆解输出为 [{role, task}]；角色非法/auto 时按子任务关键词自动路由。"""
    data = _extract_json(raw)
    if not data:
        return []
    items = data.get("tasks")
    if not isinstance(items, list):
        return []
    tasks = []
    for item in items:
        if not isinstance(item, dict):
            continue
        task = str(item.get("task") or "").strip()
        if not task:
            continue
        role = str(item.get("role") or "").strip()
        if role not in agent.ROLE_LABELS or role == "auto":
            role = agent.select_role(task or question)
        tasks.append({"role": role, "task": task})
        if len(tasks) >= MAX_SUBTASKS:
            break
    return tasks


def decompose(question, history=None):
    """拆解任务并分配角色；模型失败/输出不合法时回退为单个子任务。"""
    roles = "\n".join(
        f"- {key}（{label}）" for key, label in agent.ROLE_LABELS.items()
    )
    prompt = COLLAB_PROMPT_TEMPLATE.format(
        roles=roles,
        question=question,
        history=_history_text(history),
    )
    try:
        raw = chat_with_llm(prompt, think=False)
    except Exception as exc:
        log.warning("多 Agent 任务拆解失败，回退单任务：%s", exc)
        raw = ""
    tasks = parse_tasks(raw, question)
    if not tasks:
        tasks = [{"role": agent.select_role(question), "task": question}]
    return tasks


def _format_results(results):
    lines = []
    for i, item in enumerate(results, 1):
        lines.append(
            f"[{i}] 角色：{item.get('role_label') or item.get('role')}\n"
            f"子任务：{item.get('task')}\n"
            f"结果：{str(item.get('answer') or '')[:1500]}"
        )
    return "\n\n".join(lines) or "（没有子任务结果）"


def synthesize(question, results, history=None):
    """汇总子任务结果；模型失败/返回空时退回收到的结果拼接。"""
    prompt = SYNTH_PROMPT_TEMPLATE.format(
        results=_format_results(results),
        question=question,
        history=_history_text(history),
    )
    try:
        answer = str(chat_with_llm(prompt, think=False) or "").strip()
    except Exception as exc:
        log.warning("多 Agent 结果汇总失败，退回拼接：%s", exc)
        answer = ""
    if answer:
        return answer
    lines = []
    for i, item in enumerate(results, 1):
        label = item.get("role_label") or item.get("role")
        lines.append(f"{i}. {label}（{item.get('task')}）：{item.get('answer')}")
    return "\n".join(lines) or "（没有子任务结果）"


def _pending_input(pending):
    args = pending.get("args") or {}
    value = (args.get("query") or args.get("url") or args.get("text")
             or json.dumps(args, ensure_ascii=False))
    return str(value)[:200]


def _delegate_step(task, role, result, approved=None):
    """把一次子 Agent 执行整理成轨迹里的 delegate 步骤。"""
    sub_steps = result.get("steps") or []
    tools = []
    for step in sub_steps:
        if isinstance(step, dict) and step.get("type") == "tool" and step.get("tool"):
            tools.append(step["tool"])
    entry = {
        "type": "delegate",
        "role": role,
        "role_label": agent.ROLE_LABELS.get(role, role),
        "task": task,
        "status": result.get("status", "ok"),
        "answer": str(result.get("answer") or "")[:800],
        "tools": tools,
        "sub_steps": len(sub_steps),
    }
    if approved is not None:
        entry["approved"] = bool(approved)
    return entry


def _result_entry(task, role, result):
    return {
        "role": role,
        "role_label": agent.ROLE_LABELS.get(role, role),
        "task": task,
        "status": result.get("status", "ok"),
        "answer": str(result.get("answer") or ""),
    }


def _plan_text(tasks):
    return [
        f"{agent.ROLE_LABELS.get(t['role'], t['role'])}：{t['task']}" for t in tasks
    ]


def _finish(question, tasks, results, steps, history):
    answer = synthesize(question, results, history)
    steps.append({"type": "final", "text": answer})
    return {
        "answer": answer,
        "steps": steps,
        "status": "ok",
        "error": "",
        "plan": _plan_text(tasks),
        "role": MULTI_ROLE,
        "role_label": MULTI_LABEL,
        "tasks": tasks,
        "results": results,
    }


def _execute(question, tasks, results, steps, index, max_steps, history, user_id):
    """从 index 开始顺序执行子任务；子 Agent 挂起审批时返回 pending 检查点。"""
    while index < len(tasks):
        current = tasks[index]
        role = current["role"]
        sub = agent.run_agent(current["task"], max_steps=max_steps,
                              user_id=user_id, role=role)
        if sub.get("status") == "pending_approval":
            pending = sub.get("pending") or {}
            steps = steps + [{
                "type": "approval_required",
                "tool": pending.get("tool", ""),
                "input": _pending_input(pending),
                "preview": pending.get("preview", ""),
                "role": role,
                "role_label": agent.ROLE_LABELS.get(role, role),
                "task": current["task"],
            }]
            checkpoint = {
                "mode": "collab",
                "question": question,
                "max_steps": max_steps,
                "tasks": tasks,
                "index": index,
                "results": results,
                "steps": steps,
                "history": history or [],
                "role": MULTI_ROLE,
                "sub_checkpoint": sub.get("_checkpoint"),
            }
            return {
                "answer": "",
                "steps": steps,
                "status": "pending_approval",
                "error": "",
                "plan": _plan_text(tasks),
                "role": MULTI_ROLE,
                "role_label": MULTI_LABEL,
                "tasks": tasks,
                "results": results,
                "pending": pending,
                "_checkpoint": checkpoint,
            }
        steps.append(_delegate_step(current["task"], role, sub))
        results.append(_result_entry(current["task"], role, sub))
        index += 1
    return _finish(question, tasks, results, steps, history)


def run_collab(question, user_id=None, max_steps=3, history=None):
    """多 Agent 协作入口：拆解 → 子 Agent 执行 → 汇总。"""
    if not agent._mcp_loaded:
        agent.refresh_mcp_tools()
    tasks = decompose(question, history)
    steps = [{"type": "plan", "mode": "collab", "steps": _plan_text(tasks)}]
    return _execute(question, tasks, [], steps, 0, max_steps, history, user_id)


def resume_collab_with_approval(checkpoint, approved, user_id=None):
    """用户确认/拒绝子 Agent 挂起的工具调用后，继续协作流程。"""
    checkpoint = checkpoint or {}
    tasks = list(checkpoint.get("tasks") or [])
    index = int(checkpoint.get("index") or 0)
    results = list(checkpoint.get("results") or [])
    steps = list(checkpoint.get("steps") or [])
    max_steps = int(checkpoint.get("max_steps") or 3)
    question = checkpoint.get("question") or ""
    history = checkpoint.get("history") or []

    if index >= len(tasks):
        return _finish(question, tasks, results, steps, history)

    current = tasks[index]
    role = current["role"]
    resumed = agent.resume_agent_with_approval(
        checkpoint.get("sub_checkpoint") or {}, approved, user_id=user_id)
    if resumed.get("status") == "pending_approval":
        pending = resumed.get("pending") or {}
        steps = steps + [{
            "type": "approval_required",
            "tool": pending.get("tool", ""),
            "input": _pending_input(pending),
            "preview": pending.get("preview", ""),
            "role": role,
            "role_label": agent.ROLE_LABELS.get(role, role),
            "task": current["task"],
        }]
        new_checkpoint = dict(checkpoint)
        new_checkpoint["steps"] = steps
        new_checkpoint["sub_checkpoint"] = resumed.get("_checkpoint")
        return {
            "answer": "",
            "steps": steps,
            "status": "pending_approval",
            "error": "",
            "plan": _plan_text(tasks),
            "role": MULTI_ROLE,
            "role_label": MULTI_LABEL,
            "tasks": tasks,
            "results": results,
            "pending": pending,
            "_checkpoint": new_checkpoint,
        }

    steps.append(_delegate_step(current["task"], role, resumed, approved=approved))
    results.append(_result_entry(current["task"], role, resumed))
    return _execute(question, tasks, results, steps, index + 1,
                    max_steps, history, user_id)
