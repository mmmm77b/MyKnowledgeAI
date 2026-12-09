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
