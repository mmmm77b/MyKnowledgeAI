"""Agent 评估：跑 data/agent_eval_set.json，统计任务通过率、耗时、步骤数。

用法：
    .venv\\Scripts\\python.exe scripts\\eval_agent.py
    .venv\\Scripts\\python.exe scripts\\eval_agent.py --json
    .venv\\Scripts\\python.exe scripts\\eval_agent.py --max-steps 5
    .venv\\Scripts\\python.exe scripts\\eval_agent.py --ids rrf_fusion,negative_guitar

评分口径：最终答案包含任一 expect_keywords，且调用了任一 expect_tools（若配置），
且 status == "ok"；负例题要求不包含任何 forbidden_keywords。
规划题（with_plan: true）额外要求生成至少 min_plan_steps 步计划并写入 steps 轨迹。
角色题（expect_role）额外要求实际解析出的角色一致。
审批题（expect_approval: true）会临时把 MKAI_AGENT_APPROVAL_TOOLS 设为 approval_tools，
要求先挂起为 pending_approval，再由 resume_agent_with_approval 允许执行或拒绝；
配置 expect_preview_keywords 的题额外检查挂起时的操作预览包含任一关键词（写工具预览）。
协作题（collaborate: true）调用多 Agent 协作入口，要求 role == "multi"、
轨迹含至少 min_subtasks 个 delegate 步骤且写入协作计划；parallel: true 的题额外要求
协作结果标记 parallel == True（并行子任务执行）。
注意：需要 Ollama 在跑（Agent 会真实调用模型与工具）。
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL_SET = ROOT / "data" / "agent_eval_set.json"


def load_eval_set(path=EVAL_SET):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def select_items(items, ids=None, limit=0):
    """按 --ids（逗号分隔）和 --limit 挑选要跑的题。

    --ids 按传入顺序返回；有未知 id 抛 ValueError（避免拼错 id 静默跑 0 题）。
    """
    raw = (ids or "").strip()
    if raw:
        wanted = [x.strip() for x in raw.split(",") if x.strip()]
        by_id = {it.get("id"): it for it in items}
        unknown = [x for x in wanted if x not in by_id]
        if unknown:
            raise ValueError(f"未知的评估题 id：{', '.join(unknown)}")
        seen = set()
        selected = []
        for x in wanted:
            if x not in seen:
                seen.add(x)
                selected.append(by_id[x])
        items = selected
    if limit > 0:
        items = items[:limit]
    return items


def called_tools(steps):
    return {s.get("tool") for s in (steps or []) if s.get("type") == "tool" and s.get("tool")}


def score_run(item, result):
    """返回一条评估结果（不含答案正文）。"""
    answer = result.get("answer") or ""
    steps = result.get("steps") or []
    status = result.get("status", "ok")
    keywords = item.get("expect_keywords") or []
    keyword_hit = any(k.lower() in answer.lower() for k in keywords if k)
    forbidden = item.get("forbidden_keywords") or []
    leaked = any(k.lower() in answer.lower() for k in forbidden if k)
    tools = called_tools(steps)
    expect_tools = item.get("expect_tools") or []
    tool_hit = (not expect_tools) or bool(tools & set(expect_tools))
    plan = result.get("plan") or []
    expect_plan = bool(item.get("with_plan"))
    min_plan = item.get("min_plan_steps", 2)
    plan_in_trace = any(s.get("type") == "plan" for s in steps)
    plan_hit = (len(plan) >= min_plan and plan_in_trace) if expect_plan else True
    expect_role = item.get("expect_role")
    role = result.get("role") or ""
    role_hit = (not expect_role) or role == expect_role
    expect_approval = bool(item.get("expect_approval"))
    approval_hit = (not expect_approval) or bool(result.get("_approval_hit"))
    expect_collab = bool(item.get("collaborate"))
    min_subtasks = item.get("min_subtasks", 2)
    subtasks = sum(1 for s in steps if s.get("type") == "delegate")
    collab_hit = (not expect_collab) or (
        role == "multi" and subtasks >= min_subtasks and plan_in_trace
    )
    expect_parallel = bool(item.get("parallel"))
    parallel_hit = (not expect_parallel) or bool(result.get("parallel"))
    expect_preview = item.get("expect_preview_keywords") or []
    preview_text = result.get("_preview") or " ".join(
        str(s.get("preview") or "") for s in steps)
    preview_hit = (not expect_preview) or any(
        k in preview_text for k in expect_preview if k)
    passed = (status == "ok" and keyword_hit and tool_hit and not leaked
              and plan_hit and role_hit and approval_hit and collab_hit
              and parallel_hit and preview_hit)
    return {
        "id": item.get("id"),
        "category": item.get("category") or "uncategorized",
        "status": status,
        "passed": passed,
        "keyword_hit": keyword_hit,
        "tool_hit": tool_hit,
        "leaked": leaked,
        "plan_hit": plan_hit,
        "plan_steps": len(plan),
        "role": role,
        "role_hit": role_hit,
        "approval_hit": approval_hit,
        "subtasks": subtasks,
        "collab_hit": collab_hit,
        "parallel_hit": parallel_hit,
        "preview_hit": preview_hit,
        "tools": sorted(tools),
        "steps": len(steps),
        "conflicts": len(result.get("conflicts") or []),
    }


def evaluate(items, max_steps=5, runner=None, resumer=None, collab_runner=None):
    """逐题运行 Agent。runner / resumer / collab_runner 可注入（测试用）。"""
    if runner is None:
        from backend.agent import run_agent as runner
    if resumer is None:
        from backend.agent import resume_agent_with_approval as resumer
    if collab_runner is None:
        from backend.collab import run_collab as collab_runner
    details = []
    for item in items:
        started = time.perf_counter()
        prev_approval_env = os.environ.get("MKAI_AGENT_APPROVAL_TOOLS")
        try:
            if item.get("collaborate"):
                collab_kwargs = {"max_steps": max_steps}
                if item.get("parallel"):
                    collab_kwargs["parallel"] = True
                if item.get("space_id") is not None:
                    collab_kwargs["space_id"] = item["space_id"]
                result = collab_runner(item["question"], **collab_kwargs) or {}
            else:
                kwargs = {"max_steps": max_steps}
                if item.get("with_plan"):
                    kwargs["with_plan"] = True
                if item.get("role"):
                    kwargs["role"] = item["role"]
                if item.get("space_id") is not None:
                    kwargs["space_id"] = item["space_id"]
                if item.get("approval_tools"):
                    os.environ["MKAI_AGENT_APPROVAL_TOOLS"] = item["approval_tools"]
                result = runner(item["question"], **kwargs) or {}
            if item.get("expect_approval"):
                paused = result.get("status") == "pending_approval"
                checkpoint = result.get("_checkpoint")
                reject = bool(item.get("reject_approval"))
                if paused and checkpoint:
                    pending = result.get("pending") or {}
                    pending_preview = pending.get("preview") or checkpoint.get("preview") or ""
                    resumed = resumer(checkpoint, not reject) or {}
                    if pending_preview and not resumed.get("_preview"):
                        resumed["_preview"] = pending_preview
                    resumed_steps = resumed.get("steps") or []
                    if reject:
                        approval_hit = (
                            resumed.get("status") == "ok"
                            and any(s.get("type") == "tool_rejected" for s in resumed_steps)
                            and not any(s.get("type") == "tool" and s.get("approved")
                                        for s in resumed_steps)
                        )
                    else:
                        approval_hit = (
                            resumed.get("status") == "ok"
                            and any(s.get("type") == "tool" and s.get("approved")
                                    for s in resumed_steps)
                        )
                    resumed["_approval_hit"] = approval_hit
                    result = resumed
                else:
                    result["_approval_hit"] = False
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            detail = score_run(item, result)
            detail["elapsed_ms"] = elapsed_ms
        except Exception as exc:
            detail = {
                "id": item.get("id"),
                "category": item.get("category") or "uncategorized",
                "status": "error",
                "passed": False,
                "keyword_hit": False,
                "tool_hit": False,
                "leaked": False,
                "plan_hit": False,
                "plan_steps": 0,
                "role": "",
                "role_hit": False,
                "approval_hit": False,
                "subtasks": 0,
                "collab_hit": False,
                "parallel_hit": False,
                "preview_hit": False,
                "tools": [],
                "steps": 0,
                "conflicts": 0,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
                "error": f"{type(exc).__name__}: {exc}",
            }
        finally:
            if prev_approval_env is None:
                os.environ.pop("MKAI_AGENT_APPROVAL_TOOLS", None)
            else:
                os.environ["MKAI_AGENT_APPROVAL_TOOLS"] = prev_approval_env
        details.append(detail)
    return details


def summarize(details):
    total = len(details)
    passed = sum(1 for d in details if d.get("passed"))
    elapsed = [d["elapsed_ms"] for d in details if d.get("elapsed_ms") is not None]
    steps = [d.get("steps", 0) for d in details]
    by_category = {}
    for d in details:
        cat = d.get("category") or "uncategorized"
        bucket = by_category.setdefault(cat, {"n": 0, "passed": 0})
        bucket["n"] += 1
        bucket["passed"] += 1 if d.get("passed") else 0
    for bucket in by_category.values():
        bucket["pass_rate"] = round(bucket["passed"] / bucket["n"], 4) if bucket["n"] else 0.0
    return {
        "n": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "avg_steps": round(sum(steps) / total, 2) if total else 0.0,
        "avg_elapsed_ms": round(sum(elapsed) / len(elapsed)) if elapsed else None,
        "conflict_signals": sum(d.get("conflicts", 0) for d in details),
        "by_category": by_category,
    }


def main():
    parser = argparse.ArgumentParser(description="Agent 评估")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--max-steps", type=int, default=5)
    parser.add_argument("--eval-set", default=str(EVAL_SET))
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题")
    parser.add_argument("--ids", default="", help="只跑指定 id（逗号分隔，如 a,b）")
    args = parser.parse_args()

    items = load_eval_set(args.eval_set).get("items", [])
    try:
        items = select_items(items, ids=args.ids, limit=args.limit)
    except ValueError as exc:
        print(f"错误：{exc}")
        return 2
    if not items:
        print("没有匹配的评估题")
        return 2
    details = evaluate(items, max_steps=args.max_steps)
    summary = summarize(details)

    if args.json:
        print(json.dumps({"summary": summary, "details": details},
                         ensure_ascii=False, indent=2))
        return 0 if summary["pass_rate"] >= 1.0 else 1

    print(f"Agent 评估集：{len(items)} 题 · max_steps={args.max_steps}")
    print("=" * 56)
    for d in details:
        mark = "✓" if d.get("passed") else "✗"
        print(f"{mark} [{d.get('id')}] status={d.get('status')} "
              f"role={d.get('role') or '-'} "
              f"tools={','.join(d.get('tools') or []) or '-'} "
              f"steps={d.get('steps')} plan={d.get('plan_steps', 0)} "
              f"subtasks={d.get('subtasks', 0)} "
              f"elapsed={d.get('elapsed_ms')}ms")
        if d.get("error"):
            print("    error:", d["error"])
    print("-" * 56)
    print(f"通过率 = {summary['pass_rate']:.1%} ({summary['passed']}/{summary['n']}) · "
          f"平均步骤 {summary['avg_steps']} · 平均耗时 {summary['avg_elapsed_ms']} ms")
    print("分类：")
    for cat, s in summary["by_category"].items():
        print(f"  {cat}: {s['passed']}/{s['n']} ({s['pass_rate']:.1%})")
    return 0 if summary["pass_rate"] >= 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
