"""summarize（结构化笔记）的测试：_extract_json 的容错 + build_note 的兜底。"""

from backend import summarize


def test_extract_json_plain():
    assert summarize._extract_json('{"tldr": "x"}') == {"tldr": "x"}


def test_extract_json_from_code_fence():
    raw = '好的，这是结果：\n```json\n{"tldr": "一句话"}\n```'
    assert summarize._extract_json(raw) == {"tldr": "一句话"}


def test_extract_json_with_surrounding_text():
    raw = '我认为 JSON 是：{"tldr": "abc", "tags": ["a"]} 完了'
    assert summarize._extract_json(raw) == {"tldr": "abc", "tags": ["a"]}


def test_extract_json_invalid_returns_none():
    assert summarize._extract_json("这不是 JSON") is None
    assert summarize._extract_json("") is None
    assert summarize._extract_json(None) is None
    assert summarize._extract_json("[1,2,3]") is None   # 不是 dict


def test_build_note_too_short_returns_none():
    assert summarize.build_note("t", "太短") is None


def test_build_note_success(monkeypatch):
    monkeypatch.setattr(
        summarize, "chat_with_llm",
        lambda prompt, think=None: '{"tldr":"一句话","points":["a","b"],"tags":["t"]}',
    )
    text = "x" * 200
    note = summarize.build_note("标题", text)
    assert note["tldr"] == "一句话"
    assert note["points"] == ["a", "b"]
    # 缺的字段要补齐
    assert note["lecture"] == ""
    assert note["problem"] == ""


def test_build_note_llm_error_returns_none(monkeypatch):
    def boom(prompt, think=None):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(summarize, "chat_with_llm", boom)
    assert summarize.build_note("t", "x" * 200) is None


def test_build_note_bad_json_returns_none(monkeypatch):
    monkeypatch.setattr(summarize, "chat_with_llm", lambda prompt, think=None: "不是JSON")
    assert summarize.build_note("t", "x" * 200) is None


def test_build_note_normalizes_non_list_points(monkeypatch):
    monkeypatch.setattr(
        summarize, "chat_with_llm",
        lambda prompt, think=None: '{"tldr":"x","points":"单个点","tags":"一个标签"}',
    )
    note = summarize.build_note("t", "x" * 200)
    assert note["points"] == ["单个点"]
    assert note["tags"] == ["一个标签"]
