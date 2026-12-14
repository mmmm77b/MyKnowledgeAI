"""混合检索的纯函数测试（不碰 DB / Ollama）。"""

from backend import hybrid_search


def test_tokenize_splits_english_and_chinese():
    tokens = hybrid_search._tokenize("AI 技术 RAG")
    assert "ai" in tokens
    assert "rag" in tokens
    # 中文被切成 bigram
    assert any(len(t) == 2 for t in tokens if not t.isascii())


def test_rrf_combines_two_rankings():
    keyword = [
        {"chunk_id": 1, "content": "a"},
        {"chunk_id": 2, "content": "b"},
    ]
    vector = [
        {"chunk_id": 2, "content": "b"},
        {"chunk_id": 3, "content": "c"},
    ]
    fused = hybrid_search._rrf_fuse(keyword, vector, top_k=2)
    ids = [f["chunk_id"] for f in fused]
    # chunk 2 同时出现在两路，RRF 分数更高，应排第一
    assert ids[0] == 2
    assert len(fused) == 2


def test_rerank_is_identity_by_default():
    data = [{"chunk_id": 1, "content": "x"}]
    assert hybrid_search.rerank(data, "q") == data


def test_keyword_search_returns_chunk_id(test_db):
    """回归：keyword_search 的字段名必须和 vector_search 一致（都是 chunk_id）。

    曾经 keyword_search 返回的是 `id`，导致 _rrf_fuse 里 r["chunk_id"] 报 KeyError。
    """
    from backend.database import get_connection
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 0, 'RAG 检索增强生成')"
        )
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 1, '完全无关的内容')"
        )
        conn.commit()
    finally:
        conn.close()

    results = hybrid_search.keyword_search("RAG", top_k=5)

    assert results, "应该至少命中一条"
    # 关键断言：每条结果都有 chunk_id 字段，且能用于 RRF 融合
    for r in results:
        assert "chunk_id" in r
    # 能直接喂给 _rrf_fuse 而不报 KeyError
    hybrid_search._rrf_fuse(results, [], top_k=3)
