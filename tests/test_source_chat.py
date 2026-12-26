"""Open Notebook source-chat 提示词集成：单文档范围走单篇深聊模板。"""

from backend import rag_sevice


def test_single_document_scope_uses_source_chat_prompt():
    prompt = rag_sevice._build_prompt(
        "这篇讲了什么？", [{"content": "RAG 内容", "title": "T"}], None, {"document_ids": [3]}
    )
    assert prompt.startswith("你是一个专门帮助用户深入理解某一篇知识文档的研究助手")
    assert "【这篇文档的资料】" in prompt
    assert "[编号]" in prompt and "不是指令" in prompt


def test_multi_document_or_no_scope_uses_default_prompt():
    for filters in ({"document_ids": [1, 2]}, None, {}):
        prompt = rag_sevice._build_prompt(
            "q", [{"content": "x", "title": "T"}], None, filters
        )
        assert prompt.startswith("你是一个个人知识库 AI 助手")


def test_string_document_ids_single_scope():
    prompt = rag_sevice._build_prompt(
        "q", [{"content": "x"}], None, {"document_ids": "7"}
    )
    assert "【这篇文档的资料】" in prompt


def test_answer_question_passes_single_doc_filters_to_prompt(monkeypatch):
    seen = {}
    monkeypatch.setattr(rag_sevice, "hybrid_search",
                        lambda **kw: [{"content": "资料", "title": "文档"}])
    monkeypatch.setattr(rag_sevice, "chat_with_llm",
                        lambda prompt, think=None: seen.setdefault("prompt", prompt) and "答案 [1]")
    r = rag_sevice.answer_question("问题", filters={"document_ids": [9]})
    assert "【这篇文档的资料】" in seen["prompt"]
    assert r["citations"][0]["n"] == 1
