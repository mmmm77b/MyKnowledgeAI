"""crawl_runs 每轮抓取/入库账本。"""

from fastapi.testclient import TestClient

from backend import hotspot
from backend.database import get_connection
from backend.main import app


def test_migration_031_creates_crawl_runs(test_db):
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(crawl_runs)")]
    finally:
        conn.close()
    assert {"id", "started_at", "finished_at", "fetched", "new_items",
            "ingested", "ok_sources", "failed_sources", "duration_ms", "error"} <= set(cols)


def test_crawl_all_writes_crawl_run(test_db, monkeypatch):
    class _Item:
        url = "https://example.com/a"
        title = "A"
        external_id = "1"

    monkeypatch.setattr(hotspot, "load_config", lambda: {
        "settings": {},
        "sources": [
            {"id": "hn", "name": "HN", "weight": 1.0, "enabled": True},
            {"id": "off", "name": "Off", "weight": 1.0, "enabled": False},
        ],
    })
    monkeypatch.setattr(hotspot, "crawl_source", lambda s, st: ([_Item()], "rss", 5, ""))
    monkeypatch.setattr(hotspot, "save_items", lambda source, items: 1)
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)
    hotspot.crawl_all()
    runs = hotspot.list_crawl_runs(5)
    assert len(runs) == 1
    r = runs[0]
    assert r["fetched"] == 1 and r["new_items"] == 1
    assert r["ok_sources"] == 1 and r["failed_sources"] == 0
    assert r["started_at"] and r["finished_at"] and r["duration_ms"] >= 0


def test_crawl_run_records_failed_sources(test_db, monkeypatch):
    monkeypatch.setattr(hotspot, "load_config", lambda: {
        "settings": {},
        "sources": [{"id": "hn", "name": "HN", "weight": 1.0, "enabled": True}],
    })
    monkeypatch.setattr(hotspot, "crawl_source", lambda s, st: (_ for _ in ()).throw(RuntimeError("boom")))
    hotspot.crawl_all()
    r = hotspot.list_crawl_runs(1)[0]
    assert r["fetched"] == 0 and r["new_items"] == 0
    assert r["ok_sources"] == 0 and r["failed_sources"] == 1
    assert "RuntimeError" in (r["error"] or "")


def test_crawl_runs_api(test_db):
    with TestClient(app) as client:
        r = client.get("/crawl/runs?limit=5")
    assert r.status_code == 200
    assert "runs" in r.json()
