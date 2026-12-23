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


def test_parse_order_from_llm_reply():
    assert hybrid_search._parse_order("3,1,2", 3) == [2, 0, 1]
    assert hybrid_search._parse_order("2", 3) == [1]
    # 越界/重复会被忽略
    assert hybrid_search._parse_order("9,99", 3) == []
    assert hybrid_search._parse_order("abc", 3) == []
    assert hybrid_search._parse_order("1,1,2", 3) == [0, 1]


def test_parse_rerank_selection_returns_only_chosen_candidates():
    assert hybrid_search._parse_rerank_selection("2,1,3", 3) == [1, 0, 2]
    assert hybrid_search._parse_rerank_selection("2", 3) == [1]
    assert hybrid_search._parse_rerank_selection("2,2", 3) == [1]


def test_parse_rerank_selection_zero_means_nothing_relevant():
    assert hybrid_search._parse_rerank_selection("0", 3) == []
    assert hybrid_search._parse_rerank_selection(" 0\n", 3) == []
    assert hybrid_search._parse_rerank_selection("0,0", 3) == []


def test_parse_rerank_selection_invalid_output_returns_none():
    for raw in ("", "   ", "abc", "9,99", "0,2", "0,abc"):
        assert hybrid_search._parse_rerank_selection(raw, 3) is None


def test_rerank_drops_candidates_the_model_does_not_select(monkeypatch):
    data = [
        {"chunk_id": 1, "content": "关于猫的介绍"},
        {"chunk_id": 2, "content": "关于狗的讲解"},
        {"chunk_id": 3, "content": "关于兔子的文章"},
    ]
    hybrid_search.reset_rerank_cache()
    monkeypatch.setattr(hybrid_search, "chat_with_llm", lambda prompt, think=None, timeout=None: "3")

    out = hybrid_search.rerank(data, "兔子")

    assert [item["chunk_id"] for item in out] == [3]


def test_rerank_zero_returns_no_sources(monkeypatch):
    data = [
        {"chunk_id": 1, "content": "关于猫的介绍"},
        {"chunk_id": 2, "content": "关于狗的讲解"},
    ]
    hybrid_search.reset_rerank_cache()
    monkeypatch.setattr(hybrid_search, "chat_with_llm", lambda prompt, think=None, timeout=None: "0")

    assert hybrid_search.rerank(data, "量子计算") == []


def test_rerank_zero_is_cached(monkeypatch):
    """同一问题、同一候选重复问，不应反复让模型判断『都不相关』。"""
    hybrid_search.reset_rerank_cache()
    calls = []

    def fake(prompt, think=None, timeout=None):
        calls.append(prompt)
        return "0"

    monkeypatch.setattr(hybrid_search, "chat_with_llm", fake)
    data = [{"chunk_id": 1, "content": "猫"}, {"chunk_id": 2, "content": "狗"}]

    assert hybrid_search.rerank(data, "量子计算") == []
    assert hybrid_search.rerank(data, "量子计算") == []
    assert len(calls) == 1


def test_rerank_prompt_uses_longer_snippets(monkeypatch):
    """200 字截断会把唯一相关证据切掉；提示应保留候选正文前 300 字。"""
    hybrid_search.reset_rerank_cache()
    prompts = []
    long_text = "开头" + ("无关内容" * 40) + "Redis 用 sorted set 做共享限流计数"

    def fake(prompt, think=None, timeout=None):
        prompts.append(prompt)
        return "1"

    monkeypatch.setattr(hybrid_search, "chat_with_llm", fake)
    data = [
        {"chunk_id": 1, "content": long_text},
        {"chunk_id": 2, "content": "另一段无关内容"},
    ]

    out = hybrid_search.rerank(data, "Redis 限流用什么数据结构？")

    assert [item["chunk_id"] for item in out] == [1]
    assert "sorted set" in prompts[0]
    assert "只输出编号" in prompts[0]


def test_rerank_reorders_by_llm(monkeypatch):
    """rerank 按 LLM 给出的编号顺序重排；模型选了全部候选时都保留。"""
    data = [
        {"chunk_id": 1, "content": "关于猫的介绍"},
        {"chunk_id": 2, "content": "关于狗的讲解"},
        {"chunk_id": 3, "content": "关于兔子的文章"},
    ]
    # 让模型回复"编号 3,1,2"：chunk3 排最前
    monkeypatch.setattr(hybrid_search, "chat_with_llm", lambda prompt, think=None, timeout=None: "3,1,2")

    out = hybrid_search.rerank(data, "兔子")

    assert [item["chunk_id"] for item in out] == [3, 1, 2]


def test_rerank_falls_back_to_original_when_llm_breaks(monkeypatch):
    """LLM 挂了/输出解析不了 -> 原样返回，不丢结果。"""
    data = [{"chunk_id": 1, "content": "a"}, {"chunk_id": 2, "content": "b"}]

    def boom(prompt, think=None, timeout=None):
        raise RuntimeError("模型不可用")

    monkeypatch.setattr(hybrid_search, "chat_with_llm", boom)
    assert hybrid_search.rerank(data, "q") == data

    monkeypatch.setattr(hybrid_search, "chat_with_llm", lambda prompt, think=None, timeout=None: "胡言乱语")
    assert hybrid_search.rerank(data, "q") == data


def test_rerank_single_result_still_checks_relevance(monkeypatch):
    """只有 1 条候选也要判断相关性，否则无关内容会绕过门控。"""
    called = []

    def fake(prompt, think=None, timeout=None):
        called.append(1)
        return "0"

    monkeypatch.setattr(hybrid_search, "chat_with_llm", fake)
    data = [{"chunk_id": 1, "content": "x"}]
    assert hybrid_search.rerank(data, "q") == []
    assert called == [1]


def test_rerank_limits_candidates_to_budget(monkeypatch):
    """候选预算：只把前 N 条交给模型，减少提示长度与耗时。"""
    hybrid_search.reset_rerank_cache()
    prompts = []

    def fake(prompt, think=None, timeout=None):
        prompts.append(prompt)
        return "1"

    monkeypatch.setattr(hybrid_search, "chat_with_llm", fake)
    monkeypatch.setenv("MKAI_RERANK_MAX_CANDIDATES", "2")
    data = [{"chunk_id": i, "content": f"片段{i}"} for i in range(1, 6)]

    out = hybrid_search.rerank(data, "q")

    assert [item["chunk_id"] for item in out] == [1]
    assert '<candidate id="2">' in prompts[0]
    assert '<candidate id="3">' not in prompts[0]
    hybrid_search.reset_rerank_cache()


def test_rerank_passes_timeout_to_llm(monkeypatch):
    """rerank 走短超时（默认 20 秒），不让相关性判断卡住整条检索链。"""
    hybrid_search.reset_rerank_cache()
    seen = {}

    def fake(prompt, think=None, timeout=None):
        seen["think"] = think
        seen["timeout"] = timeout
        return "1"

    monkeypatch.setattr(hybrid_search, "chat_with_llm", fake)
    data = [{"chunk_id": 1, "content": "x"}]
    hybrid_search.rerank(data, "q")
    assert seen == {"think": False, "timeout": 20}

    monkeypatch.setenv("MKAI_RERANK_TIMEOUT", "7")
    hybrid_search.reset_rerank_cache()
    hybrid_search.rerank(data, "q")
    assert seen["timeout"] == 7
    hybrid_search.reset_rerank_cache()


def test_rerank_timeout_falls_back_to_original(monkeypatch):
    """模型超时（requests.Timeout 等）→ 回退原顺序，不丢候选。"""
    hybrid_search.reset_rerank_cache()

    def boom(prompt, think=None, timeout=None):
        raise TimeoutError("read timed out")

    monkeypatch.setattr(hybrid_search, "chat_with_llm", boom)
    data = [{"chunk_id": 1, "content": "a"}, {"chunk_id": 2, "content": "b"}]
    assert hybrid_search.rerank(data, "q") == data
    hybrid_search.reset_rerank_cache()


def test_keyword_search_returns_chunk_id(test_db):
    """回归：keyword_search 的字段名必须和 vector_search 一致（都是 chunk_id）。

    曾经 keyword_search 返回的是 `id`，导致 _rrf_fuse 里 r["chunk_id"] 报 KeyError。
    """
    from backend.database import get_connection
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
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


def test_rerank_cache_avoids_second_llm_call(monkeypatch):
    """风险点：rerank 慢 → TTL 缓存，同样的 query+候选只调一次 LLM。"""
    from backend import hybrid_search as hs

    hs.reset_rerank_cache()
    calls = []

    def fake(prompt, think=None, timeout=None):
        calls.append(1)
        return "3,1,2"

    monkeypatch.setattr(hs, "chat_with_llm", fake)
    data = [
        {"chunk_id": 1, "content": "关于猫的介绍"},
        {"chunk_id": 2, "content": "关于狗的讲解"},
        {"chunk_id": 3, "content": "关于兔子的文章"},
    ]
    out1 = hs.rerank(data, "兔子")
    out2 = hs.rerank(data, "兔子")
    assert len(calls) == 1
    assert [i["chunk_id"] for i in out1] == [3, 1, 2]
    assert [i["chunk_id"] for i in out2] == [3, 1, 2]
    hs.reset_rerank_cache()


def test_rerank_cache_lru_evicts_oldest_not_all(monkeypatch):
    from backend import hybrid_search as hs

    hs.reset_rerank_cache()
    monkeypatch.setattr(hs, "_RERANK_CACHE_MAX", 2)
    monkeypatch.setattr(hs, "chat_with_llm", lambda prompt, think=None, timeout=None: "1")
    data = [{"chunk_id": 1, "content": "x"}, {"chunk_id": 2, "content": "y"}]
    hs.rerank(data, "q1")
    hs.rerank(data, "q2")
    assert len(hs._RERANK_CACHE) == 2

    hs.rerank(data, "q1")          # 命中 → q1 移到最新（LRU 顺序变）
    hs.rerank(data, "q3")          # 满 → 淘汰最久未用的 q2（不是全清）
    assert len(hs._RERANK_CACHE) == 2
    queries = [k[0] for k in hs._RERANK_CACHE.keys()]
    assert "q3" in queries and "q1" in queries and "q2" not in queries
    hs.reset_rerank_cache()


def test_fts5_keyword_search(test_db):
    """FTS5 索引路径：建迁移 → 直插 chunks（触发自愈重建）→ 检索命中。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 0, 'RAG 检索增强生成')"
        )
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 1, '红烧肉做法大全')"
        )
        conn.commit()
    finally:
        conn.close()

    results = hybrid_search.keyword_search("RAG", top_k=5)
    assert results
    assert any("RAG" in r["content"] for r in results)


def test_hybrid_search_attaches_document_titles(test_db, monkeypatch):
    """检索结果带文档标题（空标题回退文件名），一次查询解决全部结果。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, title, content) "
                     "VALUES (1, 'rag.md', '检索增强生成 RAG 入门', 'body')")
        conn.execute("INSERT INTO documents (id, filename, title, content) "
                     "VALUES (2, 'untitled.txt', NULL, 'body')")
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) "
                     "VALUES (1, 0, 'RAG 是检索增强生成')")
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) "
                     "VALUES (2, 0, '另一段 RAG 内容')")
        conn.commit()
    finally:
        conn.close()

    def fake_keyword(q, top_k=5, user_id=None):
        return [
            {"chunk_id": 1, "document_id": 1, "content": "RAG 是检索增强生成", "score": 0.9},
            {"chunk_id": 2, "document_id": 2, "content": "另一段 RAG 内容", "score": 0.8},
        ]

    monkeypatch.setattr(hybrid_search, "keyword_search", fake_keyword)
    monkeypatch.setattr(hybrid_search, "vector_search", lambda q, top_k=5, user_id=None: [])

    out = hybrid_search.hybrid_search("RAG", top_k=2, use_rerank=False)

    assert out[0]["title"] == "检索增强生成 RAG 入门"
    assert out[1]["title"] == "untitled.txt"


def test_attach_document_titles_respects_user_scope(test_db):
    """别人的文档不能借标题泄露给当前用户。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, title, user_id) "
                     "VALUES (9, 'secret.md', '私有文档', 5)")
        conn.commit()
    finally:
        conn.close()
    out = [{"document_id": 9, "content": "x"}]
    hybrid_search._attach_document_titles(out, user_id=0)
    assert out[0]["title"] == ""


def test_hybrid_search_drops_low_score_vector_candidates(test_db, monkeypatch):
    """向量路低于 min_score 的候选被丢弃，避免低分片段硬答。"""
    from backend import app_settings
    monkeypatch.setattr(app_settings, "retrieval_min_score", lambda: 0.5)
    monkeypatch.setattr(hybrid_search, "keyword_search",
                        lambda q, top_k=5, user_id=None: [])
    monkeypatch.setattr(hybrid_search, "vector_search",
                        lambda q, top_k=5, user_id=None: [
                            {"chunk_id": 1, "document_id": 1, "chunk_index": 0,
                             "content": "高分片段", "score": 0.8},
                            {"chunk_id": 2, "document_id": 1, "chunk_index": 1,
                             "content": "低分片段", "score": 0.2},
                        ])
    out = hybrid_search.hybrid_search("RAG", top_k=3, use_rerank=False)
    assert len(out) == 1
    assert out[0]["chunk_id"] == 1

    # 阈值 0（默认）→ 向量路不过滤；但关键词路有命中时不做「仅向量」强门槛
    monkeypatch.setattr(app_settings, "retrieval_min_score", lambda: 0.0)
    monkeypatch.setattr(hybrid_search, "keyword_search", lambda q, top_k=5, user_id=None: [
        {"chunk_id": 3, "document_id": 1, "chunk_index": 2,
         "content": "关键词命中", "score": 1.0}])
    out2 = hybrid_search.hybrid_search("RAG", top_k=3, use_rerank=False)
    assert any(r["chunk_id"] == 2 for r in out2)


def test_vector_only_requires_stronger_score_when_keyword_empty(test_db, monkeypatch):
    """关键词路零命中时，仅向量路 0.4 的相似度不足以进入上下文。"""
    from backend import app_settings
    monkeypatch.setattr(app_settings, "retrieval_min_score", lambda: 0.0)
    monkeypatch.setattr(hybrid_search, "keyword_search",
                        lambda q, top_k=5, user_id=None: [])
    monkeypatch.setattr(hybrid_search, "vector_search",
                        lambda q, top_k=5, user_id=None: [
                            {"chunk_id": 1, "document_id": 1, "chunk_index": 0,
                             "content": "强相关片段", "score": 0.6},
                            {"chunk_id": 2, "document_id": 1, "chunk_index": 1,
                             "content": "弱相关片段", "score": 0.4},
                        ])
    out = hybrid_search.hybrid_search("完全无关的问题", top_k=3, use_rerank=False)
    assert [r["chunk_id"] for r in out] == [1]


def test_fts5_index_synced_with_chunks(test_db):
    """FTS 行数应和 chunks 一致（写入/删除同步）。"""
    from backend.database import get_connection
    from backend import fts_index
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 0, '量子计算')"
        )
        conn.commit()
        fts_index.index_chunk(conn, conn.execute("SELECT last_insert_rowid()").fetchone()[0], "量子计算")
        conn.commit()
        n1 = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        n2 = conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
        assert n1 == n2
    finally:
        conn.close()
