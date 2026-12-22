"""限流（ratelimit）的滑窗计数测试。"""

import os

from backend import ratelimit


def _set(monkeypatch, limit="5", window="60"):
    monkeypatch.setenv("MKAI_RATE_LIMIT", limit)
    monkeypatch.setenv("MKAI_RATE_WINDOW", window)


def test_allows_under_limit(monkeypatch):
    _set(monkeypatch, limit="3")
    ratelimit.reset()
    for i in range(3):
        allowed, _ = ratelimit.check("ip1", now=1000 + i)
        assert allowed


def test_blocks_over_limit(monkeypatch):
    _set(monkeypatch, limit="2")
    ratelimit.reset()
    assert ratelimit.check("ip2", now=1000)[0] is True
    assert ratelimit.check("ip2", now=1000)[0] is True
    allowed, retry = ratelimit.check("ip2", now=1000)
    assert allowed is False
    assert retry >= 1


def test_window_expires(monkeypatch):
    _set(monkeypatch, limit="1", window="10")
    ratelimit.reset()
    assert ratelimit.check("ip3", now=1000)[0] is True
    assert ratelimit.check("ip3", now=1005)[0] is False
    # 超过窗口后恢复
    assert ratelimit.check("ip3", now=1011)[0] is True


def test_per_key_isolated(monkeypatch):
    _set(monkeypatch, limit="1")
    ratelimit.reset()
    assert ratelimit.check("a", now=1000)[0] is True
    # 另一个 ip 不受影响
    assert ratelimit.check("b", now=1000)[0] is True
    assert ratelimit.check("a", now=1000)[0] is False


def test_limit_zero_disables(monkeypatch):
    _set(monkeypatch, limit="0")
    ratelimit.reset()
    for _ in range(100):
        assert ratelimit.check("ip4", now=1000)[0] is True


def test_reset_clears(monkeypatch):
    _set(monkeypatch, limit="1")
    ratelimit.reset()
    ratelimit.check("ip5", now=1000)
    ratelimit.reset()
    assert ratelimit.check("ip5", now=1000)[0] is True


def _req(host, xff):
    from types import SimpleNamespace
    return SimpleNamespace(client=SimpleNamespace(host=host),
                           headers={"x-forwarded-for": xff})


def test_client_ip_trusts_xff_only_from_loopback_by_default(monkeypatch):
    from backend.main import _client_ip
    monkeypatch.delenv("MKAI_TRUSTED_PROXIES", raising=False)
    # 非回环来源带的 XFF 不可信 → 用真实 client host
    assert _client_ip(_req("1.2.3.4", "9.9.9.9")) == "1.2.3.4"
    # 本机回环（本机反代）→ 采信 XFF
    assert _client_ip(_req("127.0.0.1", "9.9.9.9")) == "9.9.9.9"


def test_client_ip_trusted_proxies_env(monkeypatch):
    from backend.main import _client_ip
    monkeypatch.setenv("MKAI_TRUSTED_PROXIES", "1.2.3.4, 5.6.7.8")
    assert _client_ip(_req("1.2.3.4", "9.9.9.9")) == "9.9.9.9"
    assert _client_ip(_req("8.8.8.8", "9.9.9.9")) == "8.8.8.8"
    monkeypatch.setenv("MKAI_TRUSTED_PROXIES", "*")
    assert _client_ip(_req("8.8.8.8", "9.9.9.9")) == "9.9.9.9"
