"""source.auto_ingest 开关：抓取后自动对新增候选调用 start_ingest（每轮限额）。"""

from backend import hotspot


class _Item:
    def __init__(self, i):
        self.url = f"https://example.com/{i}"
        self.title = f"title{i}"
        self.external_id = str(i)
        self.published_at = None
        self.engagement = 0
        self.summary = ""


def _configure(monkeypatch, auto, items):
    monkeypatch.setattr(hotspot, "load_config", lambda: {
        "settings": {},
        "sources": [{
            "id": "hn", "name": "HN", "weight": 1.0, "enabled": True,
            "auto_ingest": auto,
        }],
    })
    monkeypatch.setattr(hotspot, "crawl_source", lambda s, st: (items, "rss", 5, ""))
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)


def test_auto_ingest_queues_new_items(test_db, monkeypatch):
    _configure(monkeypatch, True, [_Item(1), _Item(2)])
    called = []
    monkeypatch.setattr(hotspot, "start_ingest", lambda iid, user_id=0: called.append(iid))
    hotspot.crawl_all()
    assert len(called) == 2
    assert hotspot.list_crawl_runs(1)[0]["ingested"] == 2


def test_auto_ingest_default_off(test_db, monkeypatch):
    _configure(monkeypatch, False, [_Item(1)])
    called = []
    monkeypatch.setattr(hotspot, "start_ingest", lambda iid, user_id=0: called.append(iid))
    hotspot.crawl_all()
    assert called == []


def test_auto_ingest_limit_env(test_db, monkeypatch):
    _configure(monkeypatch, True, [_Item(1), _Item(2), _Item(3)])
    monkeypatch.setenv("MKAI_AUTO_INGEST_LIMIT", "1")
    called = []
    monkeypatch.setattr(hotspot, "start_ingest", lambda iid, user_id=0: called.append(iid))
    hotspot.crawl_all()
    assert len(called) == 1
