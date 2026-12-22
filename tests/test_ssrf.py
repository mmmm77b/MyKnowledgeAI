"""SSRF 防护（extract.validate_url）的测试 —— 不联网。"""

import pytest

from backend.extract import ExtractFailed, extract_article, validate_url


def test_validate_blocks_non_http_schemes():
    ok, reason = validate_url("file:///etc/passwd")
    assert ok is False and "http" in reason
    ok, reason = validate_url("ftp://example.com/x")
    assert ok is False


def test_validate_blocks_literal_private_ips():
    for url in [
        "http://127.0.0.1/admin",
        "http://localhost/x",
        "http://10.0.0.1/x",
        "http://172.16.1.1/x",
        "http://192.168.1.1/x",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/x",
    ]:
        ok, reason = validate_url(url)
        assert ok is False, f"应拒绝 {url}"


def test_validate_allows_public_hosts(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo",
                        lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))])
    ok, _ = validate_url("https://example.com/x")
    assert ok is True


def test_validate_blocks_domain_resolving_to_private(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo",
                        lambda host, port: [(2, 1, 6, "", ("192.168.0.10", 0))])
    ok, _ = validate_url("http://evil.example/x")
    assert ok is False


def test_extract_article_blocks_ssrf_before_fetching(monkeypatch):
    with pytest.raises(ExtractFailed) as exc:
        extract_article("http://127.0.0.1:8000/secret")
    assert "内网" in str(exc.value.reason)


def test_http_get_validates_each_redirect(monkeypatch):
    """http_get 跟随重定向时逐跳校验，302 到内网地址要拒绝且不再发起请求。"""
    import requests
    from backend import feeds

    class FakeResp:
        def __init__(self, status, location=None):
            self.status_code = status
            self.headers = {"location": location} if location else {}
            self.is_redirect = status in (301, 302, 303, 307, 308)

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(str(self.status_code))

    calls = []

    class FakeSession:
        def get(self, url, timeout=None, headers=None, allow_redirects=False):
            calls.append(url)
            if url == "https://ok.example/start":
                return FakeResp(302, "http://127.0.0.1:8000/admin")
            raise AssertionError(f"不应请求 {url}")

    monkeypatch.setattr(feeds, "get_session", lambda: FakeSession())
    # 初始域名解析成公网 IP；内网 IP 的字面量校验不需要 DNS
    monkeypatch.setattr("socket.getaddrinfo",
                        lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))])

    with pytest.raises(requests.exceptions.InvalidURL):
        feeds.http_get("https://ok.example/start")

    assert calls == ["https://ok.example/start"]


def test_http_get_returns_non_redirect_response(monkeypatch):
    """非重定向响应原样返回（allow_redirects=False 后正常路径）。"""
    import requests
    from backend import feeds

    class FakeResp:
        status_code = 200
        headers = {}
        is_redirect = False

        def raise_for_status(self):
            pass

    class FakeSession:
        def get(self, url, timeout=None, headers=None, allow_redirects=False):
            return FakeResp()

    monkeypatch.setattr(feeds, "get_session", lambda: FakeSession())
    monkeypatch.setattr("socket.getaddrinfo",
                        lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))])

    resp = feeds.http_get("https://ok.example/x")
    assert resp.status_code == 200
