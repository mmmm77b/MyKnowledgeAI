"""Agent 评估：跑 data/agent_eval_set.json，统计任务通过率、耗时、步骤数。

用法：
    .venv\\Scripts\\python.exe scripts\\eval_agent.py
    .venv\\Scripts\\python.exe scripts\\eval_agent.py --json
    .venv\\Scripts\\python.exe scripts\\eval_agent.py --max-steps 5

评分口径：最终答案包含任一 expect_keywords，且调用了任一 expect_tools（若配置），
且 status == "ok"；负例题要求不包含任何 forbidden_keywords。
规划题（with_plan: true）额外要求生成至少 min_plan_steps 步计划并写入 steps 轨迹。
注意：需要 Ollama 在跑（Agent 会真实调用模型与工具）。
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL_SET = ROOT / "data" / "agent_eval_set.json"


def load_eval_set(path=EVAL_SET):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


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
    passed = status == "ok" and keyword_hit and tool_hit and not leaked and plan_hit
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
        "tools": sorted(tools),
        "steps": len(steps),
    }


def evaluate(items, max_steps=5, runner=None):
    """逐题运行 Agent。runner 可注入（测试用）。"""
    if runner is None:
        from backend.agent import run_agent as runner
    details = []
    for item in items:
        started = time.perf_counter()
        try:
            kwargs = {"max_steps": max_steps}
            if item.get("with_plan"):
                kwargs["with_plan"] = True
            result = runner(item["question"], **kwargs)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            detail = score_run(item, result or {})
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
                "tools": [],
                "steps": 0,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
                "error": f"{type(exc).__name__}: {exc}",
            }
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
        "by_category": by_category,
    }


def main():
    parser = argparse.ArgumentParser(description="Agent 评估")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--max-steps", type=int, default=5)
    parser.add_argument("--eval-set", default=str(EVAL_SET))
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题")
    args = parser.parse_args()

    items = load_eval_set(args.eval_set).get("items", [])
    if args.limit > 0:
        items = items[:args.limit]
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
              f"tools={','.join(d.get('tools') or []) or '-'} "
              f"steps={d.get('steps')} plan={d.get('plan_steps', 0)} "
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
