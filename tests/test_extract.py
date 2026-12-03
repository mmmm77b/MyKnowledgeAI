"""正文抽取后端链：local → jina → 抛 ExtractFailed。

用 monkeypatch 模拟各后端，不碰网络。
"""

import pytest

from backend import extract


def test_local_success_short_circuits(monkeypatch):
    monkeypatch.setattr(extract, "extract_local", lambda url, fallback="": ("x" * 200, ""))
    monkeypatch.setattr(extract, "jina_available", lambda: True)

    def should_not_call(url, fallback=""):
        raise AssertionError("本地抓到就不该再走 Jina")

    monkeypatch.setattr(extract, "extract_jina", should_not_call)

    text, backend = extract.extract_article("https://example.com")

    assert backend == "local"
    assert len(text) == 200


def test_falls_back_to_jina_when_local_too_short(monkeypatch):
    monkeypatch.setattr(extract, "extract_local", lambda url, fallback="": ("短", "HTTPError: 521"))
    monkeypatch.setattr(extract, "jina_available", lambda: True)
    monkeypatch.setattr(extract, "extract_jina", lambda url, fallback="": "j" * 200)

    text, backend = extract.extract_article("https://example.com")

    assert backend == "jina"
    assert len(text) == 200


def test_raises_with_reason_when_all_backends_fail(monkeypatch):
    monkeypatch.setattr(extract, "extract_local", lambda url, fallback="": ("", "HTTPError: 521"))
    monkeypatch.setattr(extract, "jina_available", lambda: False)

    with pytest.raises(extract.ExtractFailed) as info:
        extract.extract_article("https://example.com")

    assert "521" in str(info.value.reason)


def test_jina_availability_follows_env(monkeypatch):
    monkeypatch.delenv("JINA_API_KEY", raising=False)
    assert extract.jina_available() is False

    monkeypatch.setenv("JINA_API_KEY", "test-key")
    assert extract.jina_available() is True


def test_jina_without_key_raises(monkeypatch):
    monkeypatch.delenv("JINA_API_KEY", raising=False)

    with pytest.raises(extract.ExtractFailed):
        extract.extract_jina("https://example.com")
