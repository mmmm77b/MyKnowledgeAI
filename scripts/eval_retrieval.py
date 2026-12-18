"""检索评估：跑 data/eval_set.json 的题，统计 hit@k / MRR。

用法：
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py --k 5
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py --no-rerank
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py --json

评分口径：一道题在返回的 top-k 片段里，只要有任意一条包含任一 expect_keyword
就算「命中」；第一个命中所在的排名 r 贡献 1/r 给 MRR。
注意：需要 Ollama 在跑（hybrid_search 要算向量；开重排还要调 qwen3）。
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL_SET = ROOT / "data" / "eval_set.json"


def load_eval_set(path=EVAL_SET):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def hit_rank(results, keywords):
    """返回第一个命中的排名 (1-based)；没命中返回 None。"""
    lowered = [k.lower() for k in keywords]
    for i, r in enumerate(results):
        text = (r.get("content") or "").lower()
        for k in lowered:
            if k and k in text:
                return i + 1
    return None


def evaluate(items, top_k=3, use_rerank=True):
    from backend.hybrid_search import hybrid_search

    details = []
    for it in items:
        question = it["question"]
        keywords = it.get("expect_keywords") or []
        try:
            results = hybrid_search(question, top_k=top_k, use_rerank=use_rerank)
        except Exception as exc:
            details.append({
                "question": question,
                "hit": None,
                "rank": None,
                "error": f"{type(exc).__name__}: {exc}",
            })
            continue
        rank = hit_rank(results, keywords)
        details.append({
            "question": question,
            "hit": rank is not None,
            "rank": rank,
            "top1": (results[0].get("content") or "")[:60] if results else "",
        })
    return details


def summarize(details, k):
    n = len(details)
    if not n:
        return {"n": 0}
    hits = [d for d in details if d.get("hit")]
    hit_at_k = len(hits) / n
    hit_at_1 = sum(1 for d in details if d.get("rank") == 1) / n
    mrr = sum(1 / d["rank"] for d in hits if d.get("rank")) / n
    return {
        "n": n,
        "k": k,
        "hit_at_k": round(hit_at_k, 4),
        "hit_at_1": round(hit_at_1, 4),
        "mrr": round(mrr, 4),
    }


def main():
    parser = argparse.ArgumentParser(description="检索评估")
    parser.add_argument("--k", type=int, default=3, help="top_k (默认 3)")
    parser.add_argument("--no-rerank", action="store_true", help="关掉 LLM 重排")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--eval-set", default=str(EVAL_SET))
    args = parser.parse_args()

    data = load_eval_set(args.eval_set)
    items = data.get("items", [])
    use_rerank = not args.no_rerank

    details = evaluate(items, top_k=args.k, use_rerank=use_rerank)
    summary = summarize(details, args.k)

    if args.json:
        print(json.dumps({"summary": summary, "details": details},
                         ensure_ascii=False, indent=2))
        return 1 if summary.get("hit_at_k", 0) < 1.0 else 0

    print(f"评估集：{len(items)} 题 · top_k={args.k} · "
          f"rerank={'on' if use_rerank else 'off'}")
    print("=" * 56)
    for i, d in enumerate(details, 1):
        mark = "✓" if d.get("hit") else "✗"
        rank = f"rank={d['rank']}" if d.get("rank") else "-"
        print(f"{i:2}. {mark} [{rank}] {d['question']}")
        if d.get("error"):
            print("      error:", d["error"])
    print("-" * 56)
    print(f"hit@{args.k} = {summary.get('hit_at_k', 0):.1%}   "
          f"hit@1 = {summary.get('hit_at_1', 0):.1%}   "
          f"MRR = {summary.get('mrr', 0):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
