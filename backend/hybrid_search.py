"""混合检索：关键词 + 向量 双路召回，RRF 融合，LLM 重排。

设计（简单能跑 + 预留升级）：
- keyword_search：不引第三方库，用 Python 侧简化 BM25（词频 + 逆文档频率）。
- vector_search：复用 retryeval 的全表余弦。
- hybrid_search：两路各召回，用 RRF（Reciprocal Rank Fusion）合并排序；
  开了 use_rerank 就让 qwen3 对候选再排一次。
- rerank：listwise LLM 重排（qwen3:8b）。Ollama 没有 rerank API，
  bge-reranker 模型也拉不下来，所以用现有 chat 模型做；以后换上
  bge-reranker / cross-encoder 只需改这一个函数。

为什么混合：纯向量对"专有名词/短查询"不灵（bge-m3 对英文缩写、新词向量不稳定），
关键词检索能兜住；反过来关键词不懂同义改写，向量能兜。两者互补。
"""

import math
import re

from backend import retryeval
from backend.database import get_connection
from backend.llm import chat_with_llm

# 中英文分词：英文按词，中文按连续串（再切 2-gram）
_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]+")


def _tokenize(text):
    tokens = []
    for word in _TOKEN_RE.findall(text or ""):
        if re.fullmatch(r"[a-zA-Z0-9]+", word):
            tokens.append(word.lower())
        else:
            # 中文按 bigram 切
            tokens.extend(word[i:i + 2] for i in range(len(word) - 1))
    return tokens


def _load_chunks(user_id=None):
    """把全部 chunk 读进内存做关键词检索。chunk 少时无所谓，多了要换索引。

    user_id 给了 → 只取该用户文档下的 chunk（多用户数据隔离）。
    """
    conn = get_connection()
    try:
        if user_id is None:
            rows = conn.execute(
                "SELECT id, document_id, chunk_index, content FROM chunks"
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.id, c.document_id, c.chunk_index, c.content
                FROM chunks c JOIN documents d ON d.id = c.document_id
                WHERE d.user_id = ?
                """,
                (user_id,),
            ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def keyword_search(query, top_k=5, user_id=None):
    """简化 BM25：按词频打分，文档频率做 IDF 加权。"""
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    chunks = _load_chunks(user_id)
    n_docs = max(len(chunks), 1)

    # 文档频率：token 出现在多少个 chunk
    df = {}
    tokenized_chunks = []
    for ch in chunks:
        tokens = _tokenize(ch["content"])
        tokenized_chunks.append(tokens)
        for t in set(tokens):
            df[t] = df.get(t, 0) + 1

    scored = []
    for ch, tokens in zip(chunks, tokenized_chunks):
        score = 0.0
        for qt in query_tokens:
            tf = tokens.count(qt)
            if tf == 0:
                continue
            # 简化 IDF：出现越少越值钱
            idf = math.log((n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5) + 1.0)
            score += (1 + math.log(1 + tf)) * idf
        if score > 0:
            scored.append({
                "chunk_id": ch["id"],
                "document_id": ch["document_id"],
                "chunk_index": ch["chunk_index"],
                "content": ch["content"],
                "score": score,
            })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def vector_search(query, top_k=5, user_id=None):
    """复用现有向量检索，统一返回结构。"""
    results = retryeval.search_similar_chunks(query, top_k=top_k, user_id=user_id)
    # retryeval 返回 {chunk_id, document_id, chunk_index, content, score}
    return [
        {
            "chunk_id": r["chunk_id"],
            "document_id": r["document_id"],
            "chunk_index": r["chunk_index"],
            "content": r["content"],
            "score": r["score"],
        }
        for r in results
    ]


def _rrf_fuse(keyword_results, vector_results, top_k, k=60):
    """RRF：对每个结果按排名打分 1/(k+rank)，两路求和。"""
    scores = {}
    meta = {}
    for rank, r in enumerate(keyword_results):
        key = r["chunk_id"]
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
        meta[key] = r
    for rank, r in enumerate(vector_results):
        key = r["chunk_id"]
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
        meta[key] = r

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    out = []
    for key, rrf_score in ranked[:top_k]:
        item = dict(meta[key])
        item["score"] = round(rrf_score, 6)
        out.append(item)
    return out


_RERANK_PROMPT = """你是一个检索结果的相关性排序器。

用户问题：{query}

候选片段（编号，共 {n} 条）：
{snippets}

请只输出一行：按与用户问题的相关性，从高到低排列的编号，用英文逗号分隔。
不要解释，不要输出其他文字。例如：3,1,5,2,4
"""


def _parse_order(raw, n):
    """从模型回复里抠出编号序列，返回 0-based 的索引列表（无效则返回 []）。"""
    nums = []
    for m in re.finditer(r"\d+", raw or ""):
        k = int(m.group())
        if 1 <= k <= n and k not in nums:
            nums.append(k)
    return [k - 1 for k in nums]


def rerank(results, query):
    """用 qwen3:8b 做 listwise 重排。

    把 query + 候选片段（编号）发给模型，让它按相关性从高到低输出编号序列，
    按这个顺序重排。解析失败就原样返回（保守，绝不因为重排失败而丢结果）。
    返回结构不变（仍是 [{'chunk_id', content, score', ...}]），顺序变。
    """
    if not results or len(results) < 2:
        return results

    n = len(results)
    snippets = "\n".join(
        f"[{i + 1}] {item.get('content', '')[:200].replace(chr(10), ' ')}"
        for i, item in enumerate(results)
    )
    prompt = _RERANK_PROMPT.format(query=query, n=n, snippets=snippets)

    try:
        raw = chat_with_llm(prompt, think=False)
    except Exception:
        return results

    order = _parse_order(raw, n)
    if not order:
        return results

    # 没被点到的片段按原顺序补在最后
    rest = [i for i in range(n) if i not in order]
    ranked = [results[i] for i in order] + [results[i] for i in rest]
    return ranked


def hybrid_search(query, top_k=3, use_rerank=False, user_id=None):
    """双路召回 + RRF 融合 +（可选）LLM 重排。

    开了 use_rerank 时：多召回一些候选 -> RRF 融合 -> LLM 重排 -> 截 top_k。
    user_id 给了 → 只在该用户的文档里检索（多用户数据隔离）。
    """
    if not (query or "").strip():
        raise ValueError("搜索问题不能为空")

    import time as _time
    from backend import metrics

    t0 = _time.perf_counter()
    # 开了重排就多召回一点候选（重排要从更大候选集里挑）
    candidate_k = max(top_k * 3, 10) if use_rerank else max(top_k * 2, 5)

    keyword_results = keyword_search(query, top_k=candidate_k, user_id=user_id)
    vector_results = vector_search(query, top_k=candidate_k, user_id=user_id)

    fused = _rrf_fuse(keyword_results, vector_results, candidate_k)
    before_top1 = fused[0]["chunk_id"] if fused else None

    if use_rerank:
        fused = rerank(fused, query)

    out = fused[:top_k]

    # 检索埋点（/metrics 有计数；/metrics/retrieval 有最近一次的明细）
    try:
        metrics.record_retrieval(
            _time.perf_counter() - t0,
            returned=len(out),
            rerank_used=bool(use_rerank),
            rerank_changed=(bool(out) and out[0]["chunk_id"] != before_top1),
            detail={
                "last_query": query[:80],
                "keyword_candidates": len(keyword_results),
                "vector_candidates": len(vector_results),
                "candidates": candidate_k,
                "returned": len(out),
                "top_score": round(float(out[0]["score"]), 4) if out else 0,
                "before_top1": before_top1,
                "after_top1": out[0]["chunk_id"] if out else None,
            },
        )
    except Exception:
        pass

    return out


if __name__ == "__main__":
    for item in hybrid_search("什么是 RAG", top_k=3):
        print(round(item["score"], 4), item["content"][:50])
