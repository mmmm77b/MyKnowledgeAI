"""多轮追问检索 query 改写（build_search_query）测试。"""

from backend import rag_sevice


def test_no_history_returns_question():
    assert rag_sevice.build_search_query("什么是 RAG", None) == "什么是 RAG"
    assert rag_sevice.build_search_query("什么是 RAG", []) == "什么是 RAG"


def test_short_followup_uses_last_user_question():
    history = [
        {"role": "user", "content": "RAG 的检索阶段是怎么做的？"},
        {"role": "assistant", "content": "..."},
    ]
    q = rag_sevice.build_search_query("那第二种呢", history)
    assert "RAG 的检索阶段" in q
    assert "那第二种呢" in q


def test_long_standalone_question_unchanged():
    history = [{"role": "user", "content": "RAG 是什么"}]
    q = "请详细说明混合检索里 BM25 和向量召回的优缺点对比及适用场景"
    assert rag_sevice.build_search_query(q, history) == q


def test_answer_question_uses_rewritten_query(monkeypatch):
    captured = {}

    def fake_hs(**kw):
        captured["query"] = kw.get("query")
        return []

    monkeypatch.setattr(rag_sevice, "hybrid_search", fake_hs)
    rag_sevice.answer_question("那第二种呢", history=[
        {"role": "user", "content": "RAG 的检索阶段是怎么做的？"}])
    assert "RAG" in captured["query"]
