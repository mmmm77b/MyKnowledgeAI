"""联网搜索（web_search）的测试：假 requests.post，不联网。"""

from backend import web_search

_SAMPLE = """
<a class="result__a" href="https://example.com/a">Example A</a>
<a class="result__snippet">这是 A 的摘要</a>
<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fb">Example B</a>
<a class="result__snippet">B snippet</a>
"""


class _R:
    text = _SAMPLE

    def raise_for_status(self):
        pass


def test_search_parses_results(monkeypatch):
    monkeypatch.setattr(web_search.requests, "post", lambda *a, **k: _R())
    out = web_search.search("hello", top_k=5)
    assert len(out) == 2
    assert out[0]["title"] == "Example A"
    assert out[0]["url"] == "https://example.com/a"
    assert "摘要" in out[0]["snippet"]
    # uddg= 包一层的链接还原
    assert out[1]["url"] == "https://example.com/b"


def test_search_returns_empty_on_error(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("no net")

    monkeypatch.setattr(web_search.requests, "post", boom)
    assert web_search.search("hello") == []


def test_search_empty_query():
    assert web_search.search("   ") == []


def test_tool_web_search(monkeypatch):
    from backend import agent

    monkeypatch.setattr(web_search, "search",
                        lambda q, top_k=3: [{"title": "T", "url": "http://u", "snippet": "S"}])
    out = agent._tool_web_search("q")
    assert "T" in out and "http://u" in out
