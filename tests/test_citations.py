"""引用溯源（citations）的测试：从回答里解析 [n] → 映射回 sources。"""

from backend import rag_sevice


RESULTS = [
    {"chunk_id": 11, "document_id": 1, "chunk_index": 0, "content": "RAG 是检索增强生成" * 5, "score": 0.91},
    {"chunk_id": 12, "document_id": 1, "chunk_index": 1, "content": "另一个片段" * 5, "score": 0.77},
]


def test_parse_citations_basic():
    out = rag_sevice.parse_citations("RAG 是检索增强生成 [1]。另一句 [2]。", RESULTS)
    assert [c["n"] for c in out] == [1, 2]
    assert out[0]["chunk_id"] == 11 and out[0]["document_id"] == 1
    assert out[0]["score"] == 0.91


def test_parse_citations_keeps_source_title():
    results = [{"chunk_id": 1, "document_id": 17, "title": "检索增强生成 RAG 入门",
                "content": "RAG 是检索增强生成", "score": 0.9}]
    out = rag_sevice.parse_citations("RAG 是检索增强生成 [1]", results)
    assert out[0]["title"] == "检索增强生成 RAG 入门"


def test_parse_citations_dedup_and_order():
    out = rag_sevice.parse_citations("[2] 先提，[1] 后提，[2] 又提", RESULTS)
    assert [c["n"] for c in out] == [1, 2]


def test_parse_citations_ignores_out_of_range():
    out = rag_sevice.parse_citations("无效引用 [9] 和 [1]", RESULTS)
    assert [c["n"] for c in out] == [1]


def test_parse_citations_no_markers():
    assert rag_sevice.parse_citations("没有引用", RESULTS) == []
    assert rag_sevice.parse_citations("", RESULTS) == []
    assert rag_sevice.parse_citations("有 [1]", []) == []


def test_build_context_numbers_sources():
    ctx = rag_sevice._build_context(RESULTS)
    assert ctx.startswith('<document index="1">')
    assert "[1] " in ctx
    assert '\n\n<document index="2">' in ctx


def test_answer_question_includes_citations(monkeypatch):
    monkeypatch.setattr(rag_sevice, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(rag_sevice, "chat_with_llm",
                        lambda prompt, think=None: "答案 [1] 来自第一条.")
    out = rag_sevice.answer_question("RAG 是什么", top_k=2)
    assert out["citations"][0]["n"] == 1
    assert out["sources"] == RESULTS


def test_answer_question_no_results_citations_empty(monkeypatch):
    monkeypatch.setattr(rag_sevice, "hybrid_search", lambda **kw: [])
    out = rag_sevice.answer_question("没有答案的问题")
    assert out["citations"] == []
    assert out["sources"] == []


def test_stream_emits_numbered_sources_and_citations(monkeypatch):
    monkeypatch.setattr(rag_sevice, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(rag_sevice, "chat_with_llm_stream",
                        lambda prompt, think=None: iter(["回答 ", "[2] ", "结束"]))
    events = list(rag_sevice.answer_question_stream("q", top_k=2))
    src_ev = [e for e in events if e["type"] == "sources"][0]
    assert [s["n"] for s in src_ev["sources"]] == [1, 2]
    cite_ev = [e for e in events if e["type"] == "citations"]
    assert cite_ev and cite_ev[0]["citations"][0]["n"] == 2
