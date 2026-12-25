"""tenacity 重试封装：瞬时失败恢复，最终失败抛错。"""

import pytest

from backend import hotspot, retry_runner


def test_run_with_retry_recovers_after_transient(monkeypatch):
    monkeypatch.setenv("MKAI_BACKEND_RETRIES", "1")
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("transient")
        return "ok"

    assert retry_runner.run_with_retry(flaky) == "ok"
    assert len(calls) == 2


def test_run_with_retry_raises_after_exhausted(monkeypatch):
    monkeypatch.setenv("MKAI_BACKEND_RETRIES", "0")
    calls = []

    def always_fail():
        calls.append(1)
        raise RuntimeError("permanent")

    with pytest.raises(RuntimeError):
        retry_runner.run_with_retry(always_fail)
    assert len(calls) == 1


def test_crawl_source_uses_retry_runner(monkeypatch):
    monkeypatch.setenv("MKAI_BACKEND_RETRIES", "1")
    calls = []

    def flaky_backend(options, settings):
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("timeout")
        return []

    monkeypatch.setitem(hotspot.adapters.BACKENDS, "rss", flaky_backend)
    items, backend, latency, error = hotspot.crawl_source(
        {"id": "t", "backends": [{"impl": "rss", "priority": 1, "url": "https://e.com/f"}]},
        {"timeout_seconds": 5},
    )
    assert backend == "rss" and error == ""
    assert len(calls) == 2
