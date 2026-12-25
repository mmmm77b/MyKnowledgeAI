"""联网搜索（web_search）的测试：假 ddgs / 假 requests，不联网。"""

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


class _FakeDDGS:
    """ddgs.DDGS 的最小假对象。"""

    def __init__(self, timeout=5, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def text(self, query, max_results=5, backend=None):
        self.backend = backend
        return [
            {"title": "Example A", "href": "https://example.com/a", "body": "这是 A 的摘要"},
            {"title": "Example B", "href": "https://example.com/b", "body": "B snippet"},
        ][:max_results]


def test_search_uses_ddgs(monkeypatch):
    monkeypatch.setattr(web_search, "DDGS", _FakeDDGS)
    out = web_search.search("hello", top_k=5)
    assert len(out) == 2
    assert out[0] == {"title": "Example A", "url": "https://example.com/a", "snippet": "这是 A 的摘要"}
    assert out[1]["url"] == "https://example.com/b"


def test_search_uses_default_backend_and_passes_env(monkeypatch):
    monkeypatch.setenv("MKAI_WEB_SEARCH_BACKEND", "duckduckgo")
    monkeypatch.setenv("MKAI_WEB_SEARCH_PROXY", "http://127.0.0.1:7897")
    monkeypatch.delenv("DDGS_PROXY", raising=False)
    seen = {}

    class FakeDDGS(_FakeDDGS):
        def __init__(self, timeout=5):
            pass

        def text(self, query, max_results=5, backend=None):
            seen["backend"] = backend
            return []

    monkeypatch.setattr(web_search, "DDGS", FakeDDGS)
    assert web_search.search("hello", top_k=3) == []
    assert seen == {"backend": "duckduckgo"}
    import os
    assert os.environ.get("DDGS_PROXY") == "http://127.0.0.1:7897"


def test_search_uses_ddgs_and_limits_top_k(monkeypatch):
    monkeypatch.setattr(web_search, "DDGS", _FakeDDGS)
    out = web_search.search("hello", top_k=1)
    assert [x["title"] for x in out] == ["Example A"]


def test_search_falls_back_to_html_parser_when_ddgs_none(monkeypatch):
    monkeypatch.setattr(web_search, "DDGS", None)
    monkeypatch.setattr(web_search.requests, "post", lambda *a, **k: _R())
    out = web_search.search("hello", top_k=5)
    assert len(out) == 2
    assert out[0]["title"] == "Example A"
    assert out[0]["url"] == "https://example.com/a"
    assert "摘要" in out[0]["snippet"]
    assert out[1]["url"] == "https://example.com/b"


def test_search_returns_empty_on_error(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("no net")

    monkeypatch.setattr(web_search, "DDGS", None)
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
