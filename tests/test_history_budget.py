"""多轮历史预算（最近消息 + 总字数）的测试。"""

from backend import rag_sevice


def test_small_history_unchanged():
    h = [{"role": "user", "content": "RAG 是什么"}, {"role": "assistant", "content": "检索增强生成"}]
    out = rag_sevice._build_history(h)
    assert "更早对话已省略" not in out
    assert "用户：RAG 是什么" in out and "助手：检索增强生成" in out


def test_trim_history_keeps_latest_and_marks_omitted():
    h = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}"} for i in range(20)]
    kept, omitted = rag_sevice._trim_history(h, max_messages=4, max_chars=10000)
    assert omitted is True
    assert [m["content"] for m in kept] == ["msg-16", "msg-17", "msg-18", "msg-19"]
    out = rag_sevice._build_history(h)
    assert "更早对话已省略" in out


def test_history_total_chars_budget():
    h = [{"role": "user", "content": "a" * 100}, {"role": "assistant", "content": "b" * 100}]
    kept, omitted = rag_sevice._trim_history(h, max_messages=10, max_chars=150)
    assert omitted is True
    assert len(kept) == 1 and kept[0]["content"] == "b" * 100
