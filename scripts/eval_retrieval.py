"""检索评估：跑 data/eval_set.json，统计总指标和分主题指标。

用法：
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py --k 5
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py --no-rerank
    .venv\\Scripts\\python.exe scripts\\eval_retrieval.py --json

评分口径：一道题在返回的 top-k 片段里，只要有任意一条包含任一 expect_keyword
就算「命中」；第一个命中所在的排名 r 贡献 1/r 给 MRR。JSON 输出包括
summary、by_category、news_coverage、details。
注意：需要 Ollama 在跑（hybrid_search 要算向量；开重排还要调 qwen3）。
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL_SET = ROOT / "data" / "eval_set.json"
CATEGORY_LABELS = {
    "article_facts": "采集文章事实",
    "technical_reference": "技术原理/实操",
    "out_of_scope": "越界负例",
    "uncategorized": "未分类",
}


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
    """跑一遍题。普通题记 hit；negative 题记「泄漏」（不该命中却命中了）。"""
    from backend.hybrid_search import hybrid_search

    details = []
    for it in items:
        question = it["question"]
        negative = bool(it.get("negative"))
        category = it.get("category") or "uncategorized"
        keywords = it.get("forbidden_keywords") if negative else (it.get("expect_keywords") or [])
        try:
            results = hybrid_search(question, top_k=top_k, use_rerank=use_rerank)
        except Exception as exc:
            details.append({
                "question": question,
                "category": category,
                "negative": negative,
                "hit": None,
                "rank": None,
                "error": f"{type(exc).__name__}: {exc}",
            })
            continue
        rank = hit_rank(results, keywords)
        if negative:
            details.append({
                "question": question,
                "category": category,
                "negative": True,
                "leaked": rank is not None,
                "leak_rank": rank,
            })
        else:
            details.append({
                "question": question,
                "category": category,
                "negative": False,
                "hit": rank is not None,
                "rank": rank,
            })
    return details


def summarize(details, k):
    """分正例/负例统计。负例正确 = 没泄漏。"""
    positives = [d for d in details if not d.get("negative")]
    negatives = [d for d in details if d.get("negative")]
    leaked_at_1 = sum(1 for d in negatives if d.get("leak_rank") == 1)
    leaked_at_k = sum(1 for d in negatives if d.get("leaked"))
    leak_rate_at_1 = round(leaked_at_1 / len(negatives), 4) if negatives else 0.0
    leak_rate_at_k = round(leaked_at_k / len(negatives), 4) if negatives else 0.0

    n = len(positives)
    if not n:
        return {
            "n": 0,
            "negative_total": len(negatives),
            "negative_leaked": leaked_at_k,
            "negative_leak_rate": leak_rate_at_k,
            "negative_leaked_at_1": leaked_at_1,
            "negative_leak_rate_at_1": leak_rate_at_1,
            "negative_leak_rate_at_k": leak_rate_at_k,
        }

    hits = [d for d in positives if d.get("hit")]
    hit_at_k = len(hits) / n
    hit_at_1 = sum(1 for d in positives if d.get("rank") == 1) / n
    mrr = sum(1 / d["rank"] for d in hits if d.get("rank")) / n

    out = {
        "n": n,
        "k": k,
        "hit_at_k": round(hit_at_k, 4),
        "hit_at_1": round(hit_at_1, 4),
        "mrr": round(mrr, 4),
        "negative_total": len(negatives),
        "negative_leaked": leaked_at_k,
        "negative_leak_rate": leak_rate_at_k,
        "negative_leaked_at_1": leaked_at_1,
        "negative_leak_rate_at_1": leak_rate_at_1,
        "negative_leak_rate_at_k": leak_rate_at_k,
    }
    return out


def summarize_by_category(details, k):
    """按评估集标注的主题分别统计，便于发现总体指标掩盖的弱项。"""
    categories = sorted({d.get("category") or "uncategorized" for d in details})
    return {
        category: summarize(
            [d for d in details if (d.get("category") or "uncategorized") == category], k
        )
        for category in categories
    }


def summarize_news_coverage(rows, hours=24):
    """统计近期采集条目中已有知识文档关联的比例；不读取条目正文。"""
    recent_items = len(rows)
    indexed_items = sum(1 for row in rows if row["document_id"] is not None)
    indexed_documents = len(
        {row["document_id"] for row in rows if row["document_id"] is not None}
    )
    return {
        "window_hours": hours,
        "recent_items": recent_items,
        "indexed_items": indexed_items,
        "indexed_documents": indexed_documents,
        "index_rate": round(indexed_items / recent_items, 4) if recent_items else 0.0,
    }


def recent_news_coverage(hours=24, now=None):
    """从 items 表读取近期条目及 document_id 状态，不读取新闻内容。"""
    from backend.database import get_connection

    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(hours=hours)).isoformat()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT document_id FROM items WHERE published_at >= ?", (since,)
        ).fetchall()
    finally:
        conn.close()
    return summarize_news_coverage(rows, hours=hours)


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
    by_category = summarize_by_category(details, args.k)
    news_coverage = recent_news_coverage()

    if args.json:
        print(json.dumps({"summary": summary, "by_category": by_category,
                          "news_coverage": news_coverage, "details": details},
                         ensure_ascii=False, indent=2))
        return 1 if summary.get("hit_at_k", 0) < 1.0 else 0

    print(f"评估集：{len(items)} 题（正例 {summary.get('n', 0)} / "
          f"负例 {summary.get('negative_total', 0)}）· top_k={args.k} · "
          f"rerank={'on' if use_rerank else 'off'}")
    print("=" * 56)
    for i, d in enumerate(details, 1):
        if d.get("negative"):
            mark = "✓ 未泄漏" if not d.get("leaked") else "✗ 泄漏"
            rank = f"rank={d['leak_rank']}" if d.get("leak_rank") else "-"
        else:
            mark = "✓" if d.get("hit") else "✗"
            rank = f"rank={d['rank']}" if d.get("rank") else "-"
        print(f"{i:2}. {mark} [{rank}] {d['question']}")
        if d.get("error"):
            print("      error:", d["error"])
    print("-" * 56)
    print(f"hit@{args.k} = {summary.get('hit_at_k', 0):.1%}   "
          f"hit@1 = {summary.get('hit_at_1', 0):.1%}   "
          f"MRR = {summary.get('mrr', 0):.3f}")
    if summary.get("negative_total"):
        total = summary.get("negative_total", 0)
        print(f"负例泄漏率：top1 {summary.get('negative_leak_rate_at_1', 0):.1%} "
              f"（{summary.get('negative_leaked_at_1', 0)}/{total}），"
              f"top{args.k} {summary.get('negative_leak_rate_at_k', 0):.1%} "
              f"（{summary.get('negative_leaked', 0)}/{total}）")
    print(f"近 {news_coverage['window_hours']} 小时资讯：{news_coverage['recent_items']} 条，"
          f"{news_coverage['indexed_items']} 条已进入知识库 "
          f"（覆盖率 {news_coverage['index_rate']:.1%}）")
    print("主题分组：")
    for category, stats in by_category.items():
        label = CATEGORY_LABELS.get(category, category)
        if stats.get("n"):
            print(f"  {label}: hit@{args.k}={stats['hit_at_k']:.1%} · "
                  f"hit@1={stats['hit_at_1']:.1%} · MRR={stats['mrr']:.3f} · n={stats['n']}")
        else:
            print(f"  {label}: top1泄漏={stats.get('negative_leak_rate_at_1', 0):.1%} · "
                  f"top{args.k}泄漏={stats.get('negative_leak_rate_at_k', 0):.1%} · "
                  f"n={stats.get('negative_total', 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
