"""反爬抓取层：curl_cffi 会话与 FlareSolverr 兜底。"""

import requests

from backend import feeds


class _Resp:
    def __init__(self, status=200, text=""):
        self.status_code = status
        self.headers = {}
        self.is_redirect = False
        self.text = text
        self.content = text.encode("utf-8")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


def _patch_dns(monkeypatch):
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))],
    )


def test_get_session_uses_curl_cffi_when_available():
    if feeds.cffi_requests is None:
        return
    # 清掉当前线程缓存，确保拿到新建会话
    if hasattr(feeds._session_local, "session"):
        del feeds._session_local.session
    session = feeds.get_session()
    assert session.__class__.__module__.startswith("curl_cffi")
    if hasattr(feeds._session_local, "session"):
        del feeds._session_local.session


def test_http_get_uses_flaresolverr_on_403(monkeypatch):
    calls = []

    class Session:
        def get(self, url, timeout=None, headers=None, allow_redirects=False):
            return _Resp(403)

    monkeypatch.setattr(feeds, "get_session", lambda: Session())
    monkeypatch.setenv("MKAI_FLARESOLVERR_URL", "http://127.0.0.1:8191")
    monkeypatch.setattr(feeds, "_flare_solverr_get",
                        lambda url, timeout: calls.append(url) or _Resp(200, "ok"))
    _patch_dns(monkeypatch)

    resp = feeds.http_get("https://blocked.example/x")

    assert resp.status_code == 200
    assert calls == ["https://blocked.example/x"]


def test_http_get_does_not_call_flaresolverr_on_404(monkeypatch):
    called = []

    class Session:
        def get(self, url, timeout=None, headers=None, allow_redirects=False):
            return _Resp(404)

    monkeypatch.setattr(feeds, "get_session", lambda: Session())
    monkeypatch.setenv("MKAI_FLARESOLVERR_URL", "http://127.0.0.1:8191")
    monkeypatch.setattr(feeds, "_flare_solverr_get",
                        lambda url, timeout: called.append(url) or _Resp(200))
    _patch_dns(monkeypatch)

    try:
        feeds.http_get("https://missing.example/x")
        raise AssertionError("should raise")
    except requests.HTTPError:
        pass

    assert called == []


def test_flare_solverr_get_builds_response(monkeypatch):
    class Result:
        def json(self):
            return {
                "status": "ok",
                "solution": {
                    "url": "https://blocked.example/x",
                    "status": 200,
                    "headers": {"content-type": "text/html"},
                    "response": "<html>solved</html>",
                },
            }

    monkeypatch.setenv("MKAI_FLARESOLVERR_URL", "http://127.0.0.1:8191")
    monkeypatch.setattr(feeds.requests, "post", lambda *a, **k: Result())
    _patch_dns(monkeypatch)

    resp = feeds._flare_solverr_get("https://blocked.example/x", 10)

    assert resp.status_code == 200
    assert resp.text == "<html>solved</html>"
