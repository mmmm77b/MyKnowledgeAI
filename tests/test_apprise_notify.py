"""可选 Apprise 通知通道测试（不联网）。"""

from backend import apprise_notify, notifications


def test_configured_urls_from_env(monkeypatch):
    monkeypatch.setenv("MKAI_APPRISE_URLS", "tgram://a/b, json://x")
    assert apprise_notify.configured_urls() == ["tgram://a/b", "json://x"]
    monkeypatch.delenv("MKAI_APPRISE_URLS", raising=False)
    assert apprise_notify.configured_urls() == []


def test_notify_disabled_without_urls(monkeypatch):
    monkeypatch.delenv("MKAI_APPRISE_URLS", raising=False)
    assert apprise_notify.notify("hello") is False


def test_notify_uses_apprise_and_returns_result(monkeypatch):
    monkeypatch.setenv("MKAI_APPRISE_URLS", "json://local")
    seen = {}

    class FakeApprise:
        def add(self, url):
            seen.setdefault("urls", []).append(url)
            return True

        def notify(self, title=None, body=None):
            seen["title"] = title
            seen["body"] = body
            return True

    monkeypatch.setattr(apprise_notify, "_apprise_cls", lambda: FakeApprise)
    assert apprise_notify.notify("hello", title="T") is True
    assert seen == {"urls": ["json://local"], "title": "T", "body": "hello"}


def test_notifications_add_calls_apprise_async(monkeypatch, test_db):
    called = []
    monkeypatch.setattr(apprise_notify, "notify_async",
                        lambda text, title="MyKnowledgeAI": called.append(text))
    nid = notifications.add(0, "新通知")
    assert nid > 0
    assert called == ["新通知"]
