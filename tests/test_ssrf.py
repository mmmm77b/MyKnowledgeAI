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
