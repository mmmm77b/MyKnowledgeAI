"""多 Agent 协作：把复杂任务拆解给不同专业子 Agent，收集结果后统一汇总。

流程：
  1. decompose：LLM 把问题拆成 2-4 个子任务并指派角色（失败回退单任务）
  2. delegate：调用 agent.run_agent(role=...) 执行每个子任务
     - 默认串行；parallel=True 时并发执行全部子任务，并按子任务超时时间（默认 180 秒，
       可用 MKAI_COLLAB_TIMEOUT 或参数覆盖）把超时的子任务标记为 timeout，不阻塞其他子任务
  3. synthesize：把各子任务结果交给 LLM 汇总成最终答案（失败回退拼接）

审批：子 Agent 挂起工具确认时，协作流程也挂起，检查点保留已完成结果与剩余任务；
    用户确认后 resume_collab_with_approval 继续未完成部分，再统一汇总。
    并行模式下多个子任务同时挂起时，按子任务顺序逐个确认。
"""

import concurrent.futures
import json
import os
import re

from backend import agent
from backend.llm import chat_with_llm
from backend.logging_utils import get_logger

log = get_logger("collab")

MAX_SUBTASKS = 4
MULTI_ROLE = "multi"
MULTI_LABEL = "多 Agent 协作"
DEFAULT_SUBTASK_TIMEOUT = 180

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
- 如果不同子任务的结果存在冲突或矛盾，请单独指出冲突点并列出各自依据，
  不要强行合并或编造结论；无法判断时说明需要进一步验证。
- 合并重复内容，突出结论与依据。
"""


def _subtask_history(question, history):
    """子 Agent 共享上下文：原对话历史 + 本次多 Agent 协作总任务说明。"""
    context = [
        {"role": "user", "content": f"多 Agent 协作总任务：{question}"},
        {"role": "assistant",
         "content": "收到。我会聚焦分配给我的子任务，并结合总任务上下文作答。"},
    ]
    if history:
        return list(history[-6:]) + context
    return context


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
        status = item.get("status") or "ok"
        status_line = f"\n状态：{status}" if status != "ok" else ""
        lines.append(
            f"[{i}] 角色：{item.get('role_label') or item.get('role')}\n"
            f"子任务：{item.get('task')}{status_line}\n"
            f"结果：{str(item.get('answer') or '')[:1500]}"
        )
    return "\n\n".join(lines) or "（没有子任务结果）"


# 确定性「结论矛盾」关键词对（正 / 反）
_CONFLICT_PAIRS = [
    ("可以", "不可以"), ("可以", "不能"), ("支持", "不支持"), ("适合", "不适合"),
    ("需要", "不需要"), ("推荐", "不推荐"), ("是", "不是"), ("有", "没有"),
    ("正确", "错误"), ("有效", "无效"), ("能用", "不能用"), ("值得", "不值得"),
]


def _norm_conflict_text(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def _char_bigrams(s):
    s = _norm_conflict_text(s)
    if len(s) < 2:
        return set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _jaccard(a, b):
    if not a and not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _polarity(text, pos, neg):
    """1 = 只含正面词；-1 = 只含反面词；0 = 无/两者都有（分不出来）。"""
    t = str(text or "")
    has_neg = neg in t
    has_pos = pos in t.replace(neg, "")
    if has_neg and not has_pos:
        return -1
    if has_pos and not has_neg:
        return 1
    return 0


def detect_conflicts(results):
    """对子任务结果做确定性的「重复 / 矛盾」信号检测（不调模型，可解释）。

    返回 list[dict]：{"type": ..., "indices": [i, j], "detail": "..."}
    type 取值：duplicate_task（子任务几乎相同）、duplicate_answer（答案几乎相同）、
               contradiction（同一关键词对结论相反）。
    """
    rs = list(results or [])
    n = len(rs)
    signals = []
    for i in range(n):
        for j in range(i + 1, n):
            a, b = rs[i], rs[j]
            # 1) 子任务重复（相同问题被派了两次）
            ta, tb = _char_bigrams(a.get("task")), _char_bigrams(b.get("task"))
            if ta and tb and _jaccard(ta, tb) >= 0.7:
                signals.append({
                    "type": "duplicate_task", "indices": [i, j],
                    "detail": f"子任务 {i + 1} 与 {j + 1} 几乎相同："
                              f"「{str(a.get('task') or '')[:60]}」",
                })
            # 2) 答案几乎相同（重复回答，不是冲突但浪费）
            aa, bb = _norm_conflict_text(a.get("answer")), _norm_conflict_text(b.get("answer"))
            if len(aa) >= 10 and aa == bb:
                signals.append({
                    "type": "duplicate_answer", "indices": [i, j],
                    "detail": f"子任务 {i + 1} 与 {j + 1} 的回答完全相同（长度 {len(aa)}）",
                })
            # 3) 结论关键词矛盾（一个说「可以」、另一个说「不可以」）
            for pos, neg in _CONFLICT_PAIRS:
                pa, pb = _polarity(a.get("answer"), pos, neg), _polarity(b.get("answer"), pos, neg)
                if pa * pb == -1:
                    pos_side = i if pa == 1 else j
                    neg_side = j if pa == 1 else i
                    signals.append({
                        "type": "contradiction", "indices": [i, j],
                        "detail": f"子任务 {pos_side + 1} 说「{pos}」、子任务 {neg_side + 1} 说「{neg}」"
                                  f"（关键词：{pos} / {neg}）",
                    })
                    break
    return signals


def _conflict_hint(signals):
    if not signals:
        return ""
    lines = [f"- {s['detail']}" for s in signals]
    return "\n\n系统检测到的确定性冲突信号（只作参考，请按证据判断）：\n" + "\n".join(lines)


def synthesize(question, results, history=None):
    """汇总子任务结果；模型失败/返回空时退回收到的结果拼接。"""
    signals = detect_conflicts(results)
    prompt = SYNTH_PROMPT_TEMPLATE.format(
        results=_format_results(results),
        question=question,
        history=_history_text(history),
    ) + _conflict_hint(signals)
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
    if result.get("error"):
        entry["error"] = str(result.get("error"))[:200]
    if approved is not None:
        entry["approved"] = bool(approved)
    return entry


def _result_entry(task, role, result):
    entry = {
        "role": role,
        "role_label": agent.ROLE_LABELS.get(role, role),
        "task": task,
        "status": result.get("status", "ok"),
        "answer": str(result.get("answer") or ""),
    }
    if result.get("error"):
        entry["error"] = str(result.get("error"))[:200]
    return entry


def _plan_text(tasks):
    return [
        f"{agent.ROLE_LABELS.get(t['role'], t['role'])}：{t['task']}" for t in tasks
    ]


def _finish(question, tasks, results, steps, history):
    answer = synthesize(question, results, history)
    conflicts = detect_conflicts(results)
    if conflicts:
        steps.append({"type": "conflict_signal", "signals": conflicts})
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
        "conflicts": conflicts,
    }


def _execute(question, tasks, results, steps, index, max_steps, history, user_id, space_id=None):
    """从 index 开始顺序执行子任务；子 Agent 挂起审批时返回 pending 检查点。"""
    sub_history = _subtask_history(question, history)
    while index < len(tasks):
        current = tasks[index]
        role = current["role"]
        kwargs = {"max_steps": max_steps, "user_id": user_id, "role": role,
                  "history": sub_history}
        if space_id is not None:
            kwargs["space_id"] = space_id
        sub = agent.run_agent(current["task"], **kwargs)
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


def resolve_timeout(timeout=None):
    """子任务超时秒数：显式参数 > 环境变量 MKAI_COLLAB_TIMEOUT > 默认 180。

    返回正数秒；<=0 或非法值表示不限时（非法环境变量回退默认）。
    """
    if timeout is None:
        raw = (os.environ.get("MKAI_COLLAB_TIMEOUT") or "").strip()
        if raw:
            try:
                timeout = float(raw)
            except ValueError:
                timeout = DEFAULT_SUBTASK_TIMEOUT
        else:
            timeout = DEFAULT_SUBTASK_TIMEOUT
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        value = float(DEFAULT_SUBTASK_TIMEOUT)
    return value if value > 0 else None


def _run_subtask(current, max_steps, user_id, history=None, space_id=None):
    """在独立线程里跑一个子 Agent；异常转成 error 结果，不影响其他子任务。"""
    role = current["role"]
    try:
        kwargs = {"max_steps": max_steps, "user_id": user_id, "role": role,
                  "history": history}
        if space_id is not None:
            kwargs["space_id"] = space_id
        return agent.run_agent(current["task"], **kwargs)
    except Exception as exc:
        log.warning("子任务执行失败（%s）：%s", role, exc)
        return {"answer": f"子任务执行失败：{exc}", "steps": [],
                "status": "error", "error": f"{type(exc).__name__}: {exc}",
                "role": role}


def _timeout_result(current, timeout):
    label = f"{timeout:g}" if isinstance(timeout, (int, float)) else "限定"
    return {"answer": f"子任务执行超时（超过 {label} 秒）", "steps": [],
            "status": "timeout", "error": f"timeout>{label}s",
            "role": current["role"]}


def _run_parallel_batch(tasks, indices, max_steps, user_id, timeout, history=None, space_id=None):
    """并发跑一批子任务，返回 {index: result}；超时的任务标记为 timeout。"""
    results = {}
    if not indices:
        return results
    pool = concurrent.futures.ThreadPoolExecutor(
        max_workers=min(len(indices), MAX_SUBTASKS),
        thread_name_prefix="collab",
    )
    try:
        futures = {
            pool.submit(_run_subtask, tasks[i], max_steps, user_id, history, space_id): i
            for i in indices
        }
        done, not_done = concurrent.futures.wait(futures, timeout=timeout)
        for future in done:
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception as exc:  # _run_subtask 已兜底，这里防御
                results[index] = {"answer": f"子任务执行失败：{exc}", "steps": [],
                                  "status": "error", "error": str(exc),
                                  "role": tasks[index]["role"]}
        for future in not_done:
            index = futures[future]
            future.cancel()
            results[index] = _timeout_result(tasks[index], timeout)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results


def _approval_step(current, pending):
    """并行模式下的审批挂起步骤（结构同串行模式）。"""
    role = current["role"]
    return {
        "type": "approval_required",
        "tool": pending.get("tool", ""),
        "input": _pending_input(pending),
        "preview": pending.get("preview", ""),
        "role": role,
        "role_label": agent.ROLE_LABELS.get(role, role),
        "task": current["task"],
    }


def _parallel_pending(question, tasks, steps, slots, pending_list, max_steps,
                      history, timeout):
    """并行协作有待确认子任务时的统一响应：按子任务顺序激活第一个挂起项。"""
    pending_list = sorted(pending_list, key=lambda item: item.get("index", 0))
    active = pending_list[0]
    index = active["index"]
    current = tasks[index]
    pending = active["pending"]
    steps = steps + [_approval_step(current, pending)]
    checkpoint = {
        "mode": "collab",
        "parallel": True,
        "question": question,
        "max_steps": max_steps,
        "timeout": timeout,
        "tasks": tasks,
        "history": history or [],
        "steps": steps,
        "slots": slots,
        "pending_list": pending_list,
        "active_index": index,
        "role": MULTI_ROLE,
    }
    return {
        "answer": "",
        "steps": steps,
        "status": "pending_approval",
        "error": "",
        "plan": _plan_text(tasks),
        "role": MULTI_ROLE,
        "role_label": MULTI_LABEL,
        "parallel": True,
        "tasks": tasks,
        "results": [s for s in slots if s is not None],
        "pending": pending,
        "_checkpoint": checkpoint,
    }


def _finish_parallel(question, tasks, slots, steps, history):
    results = [s for s in slots if s is not None]
    out = _finish(question, tasks, results, steps, history)
    out["parallel"] = True
    return out


def _start_parallel(question, tasks, steps, max_steps, history, user_id, timeout, space_id=None):
    """并行执行全部子任务：先收集结果/超时/挂起审批，再决定汇总或挂起。"""
    slots = [None] * len(tasks)
    pending_list = []
    batch = _run_parallel_batch(
        tasks, list(range(len(tasks))), max_steps, user_id, timeout,
        history=_subtask_history(question, history), space_id=space_id)
    for index, current in enumerate(tasks):
        sub = batch.get(index)
        if sub is None:
            sub = _timeout_result(current, timeout)
        if sub.get("status") == "pending_approval":
            pending_list.append({
                "index": index,
                "pending": sub.get("pending") or {},
                "sub_checkpoint": sub.get("_checkpoint"),
            })
            continue
        steps.append(_delegate_step(current["task"], current["role"], sub))
        slots[index] = _result_entry(current["task"], current["role"], sub)
    if pending_list:
        return _parallel_pending(question, tasks, steps, slots, pending_list,
                                 max_steps, history, timeout)
    return _finish_parallel(question, tasks, slots, steps, history)


def _resume_parallel(checkpoint, approved, user_id):
    """并行协作：处理当前激活的审批，再激活下一个挂起子任务或汇总。"""
    tasks = list(checkpoint.get("tasks") or [])
    slots = list(checkpoint.get("slots") or [])
    while len(slots) < len(tasks):
        slots.append(None)
    pending_list = list(checkpoint.get("pending_list") or [])
    steps = list(checkpoint.get("steps") or [])
    max_steps = int(checkpoint.get("max_steps") or 3)
    question = checkpoint.get("question") or ""
    history = checkpoint.get("history") or []
    timeout = checkpoint.get("timeout")
    active_index = checkpoint.get("active_index")

    if not pending_list:
        return _finish_parallel(question, tasks, slots, steps, history)

    active_pos = 0
    for pos, item in enumerate(pending_list):
        if item.get("index") == active_index:
            active_pos = pos
            break
    active = pending_list.pop(active_pos)
    index = active.get("index")
    if index is None or index < 0 or index >= len(tasks):
        return _finish_parallel(question, tasks, slots, steps, history)

    current = tasks[index]
    role = current["role"]
    resumed = agent.resume_agent_with_approval(
        active.get("sub_checkpoint") or {}, approved, user_id=user_id)
    if resumed.get("status") == "pending_approval":
        pending = resumed.get("pending") or {}
        pending_list.append({
            "index": index,
            "pending": pending,
            "sub_checkpoint": resumed.get("_checkpoint"),
        })
        return _parallel_pending(question, tasks, steps, slots, pending_list,
                                 max_steps, history, timeout)

    steps.append(_delegate_step(current["task"], role, resumed, approved=approved))
    slots[index] = _result_entry(current["task"], role, resumed)
    if pending_list:
        return _parallel_pending(question, tasks, steps, slots, pending_list,
                                 max_steps, history, timeout)
    return _finish_parallel(question, tasks, slots, steps, history)


def run_collab(question, user_id=None, max_steps=3, history=None,
               parallel=False, timeout=None, space_id=None):
    """多 Agent 协作入口：拆解 → 子 Agent 执行（可并行）→ 汇总。"""
    if not agent._mcp_loaded:
        agent.refresh_mcp_tools()
    tasks = decompose(question, history)
    plan_step = {"type": "plan", "mode": "collab", "steps": _plan_text(tasks)}
    steps = [plan_step]
    if parallel:
        resolved_timeout = resolve_timeout(timeout)
        plan_step["parallel"] = True
        if resolved_timeout:
            plan_step["timeout_seconds"] = resolved_timeout
        return _start_parallel(question, tasks, steps, max_steps, history,
                               user_id, resolved_timeout, space_id=space_id)
    return _execute(question, tasks, [], steps, 0, max_steps, history, user_id,
                    space_id=space_id)


def resume_collab_with_approval(checkpoint, approved, user_id=None):
    """用户确认/拒绝子 Agent 挂起的工具调用后，继续协作流程。"""
    checkpoint = checkpoint or {}
    if checkpoint.get("parallel"):
        return _resume_parallel(checkpoint, approved, user_id)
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
