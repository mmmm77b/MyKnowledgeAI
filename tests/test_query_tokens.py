"""检索查询清理（疑问词）的回归测试。"""

from backend import fts_index, hybrid_search
from backend.database import get_connection


def test_tokenize_query_drops_question_words():
    tokens = fts_index.tokenize_query("戚风蛋糕怎么烤不塌？")
    assert "怎么" not in tokens
    assert "蛋糕" in tokens
    assert "rag" in fts_index.tokenize_query("RAG 是什么")


def test_fts_search_does_not_match_only_common_question_bigram(test_db):
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'a.txt', 'body')")
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) "
                     "VALUES (1, 0, '怎么做好吃')")
        conn.commit()
    finally:
        conn.close()

    # 旧实现会被「怎么」这个高频 bigram 命中；清理查询词后不应召回
    assert hybrid_search.keyword_search("戚风蛋糕怎么烤不塌？", top_k=5) == []


def test_fts_search_still_matches_distinctive_term(test_db):
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'a.txt', 'body')")
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) "
                     "VALUES (1, 0, 'RAG 检索增强生成')")
        conn.commit()
    finally:
        conn.close()
    out = hybrid_search.keyword_search("RAG 是什么", top_k=5)
    assert out and "RAG" in out[0]["content"]
