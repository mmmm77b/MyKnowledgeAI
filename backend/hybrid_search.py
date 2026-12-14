"""混合检索：关键词 + 向量 双路召回，RRF 融合，预留重排接口。

设计（简单能跑 + 预留升级）：
- keyword_search：不引第三方库，用 Python 侧简化 BM25（词频 + 逆文档频率）。
- vector_search：复用 retryeval 的全表余弦。
- hybrid_search：两路各召回 top_k*2，用 RRF（Reciprocal Rank Fusion）合并排序。
- rerank：预留接口，现在直接返回输入，以后接 bge-reranker 或 sqlite-vec 只改这里。

为什么混合：纯向量对"专有名词/短查询"不灵（bge-m3 对英文缩写、新词向量不稳定），
关键词检索能兜住；反过来关键词不懂同义改写，向量能兜。两者互补。
"""

import math
import re

from backend import retryeval
from backend.database import get_connection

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


def _load_chunks():
    """把全部 chunk 读进内存做关键词检索。chunk 少时无所谓，多了要换索引。"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, document_id, chunk_index, content FROM chunks"
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def keyword_search(query, top_k=5):
    """简化 BM25：按词频打分，文档频率做 IDF 加权。"""
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    chunks = _load_chunks()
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


def vector_search(query, top_k=5):
    """复用现有向量检索，统一返回结构。"""
    results = retryeval.search_similar_chunks(query, top_k=top_k)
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


def rerank(results, query):
    """重排接口：预留。现在原样返回，以后接 cross-encoder / bge-reranker。

    返回结构不变，调用方无需感知是否真的重排了。
    """
    return results


def hybrid_search(query, top_k=3, use_rerank=False):
    """双路召回 + RRF 融合 + （可选）重排。"""
    if not (query or "").strip():
        raise ValueError("搜索问题不能为空")

    # 多召回一点，融合后裁剪，避免某一路太窄
    fetch_k = max(top_k * 2, 5)

    keyword_results = keyword_search(query, top_k=fetch_k)
    vector_results = vector_search(query, top_k=fetch_k)

    fused = _rrf_fuse(keyword_results, vector_results, top_k)

    if use_rerank:
        fused = rerank(fused, query)
    return fused


if __name__ == "__main__":
    for item in hybrid_search("什么是 RAG", top_k=3):
        print(round(item["score"], 4), item["content"][:50])
