"""抓取状态落库（crawl_status 表）：多 worker 共享、进行中可见、异常与启动恢复。"""

from backend import hotspot
from backend.database import get_connection


def test_migration_027_creates_crawl_status_table(test_db):
    assert test_db.get_schema_version() >= 27
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(crawl_status)")]
        row = conn.execute("SELECT COUNT(*) AS c FROM crawl_status WHERE id = 1").fetchone()
    finally:
        conn.close()
    assert {"id", "running", "started_at", "finished_at", "added", "sources", "error"} <= set(cols)
    assert row["c"] == 1


def test_crawl_status_default_shape(test_db):
    assert hotspot.crawl_status() == {
        "running": False,
        "started_at": None,
        "finished_at": None,
        "added": 0,
        "sources": [],
        "error": "",
    }


def test_crawl_status_reads_state_written_by_other_worker(test_db):
    """状态来自数据库：别的 worker 写入后，本进程 crawl_status 立即看到同一份。"""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE crawl_status SET running = 1, started_at = ?, added = ?, sources = ?, error = ? "
            "WHERE id = 1",
            (
                "2026-12-23T00:00:00+00:00",
                3,
                '[{"id": "hn", "ok": true, "backend": "hn_algolia", "count": 2,'
                ' "added": 2, "latency_ms": 12, "error": ""}]',
                "",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    status = hotspot.crawl_status()
    assert status["running"] is True
    assert status["started_at"] == "2026-12-23T00:00:00+00:00"
    assert status["added"] == 3
    assert status["sources"][0]["id"] == "hn"
    assert status["sources"][0]["ok"] is True


def test_crawl_all_persists_progress_and_final_status(test_db, monkeypatch):
    seen = {}
    config = {
        "settings": {},
        "sources": [
            {"id": "hn", "name": "HN", "weight": 1.0, "enabled": True},
            {"id": "off", "name": "Off", "weight": 1.0, "enabled": False},
        ],
    }
    monkeypatch.setattr(hotspot, "load_config", lambda: config)

    class _Item:
        url = "https://example.com/a"
        title = "A"
        external_id = "1"

    def fake_crawl(source, settings):
        # 抓取进行中：别的 worker 读库应看到 running=True 与 started_at
        seen["during"] = hotspot.crawl_status()
        return ([_Item()], "rss", 5, "")

    monkeypatch.setattr(hotspot, "crawl_source", fake_crawl)
    monkeypatch.setattr(hotspot, "save_items", lambda source, items: 1)
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)

    result = hotspot.crawl_all()

    assert result == {"status": "done", "added": 1}
    assert seen["during"]["running"] is True
    assert seen["during"]["started_at"]

    status = hotspot.crawl_status()
    assert status["running"] is False
    assert status["finished_at"]
    assert status["added"] == 1
    assert len(status["sources"]) == 1
    assert status["sources"][0]["id"] == "hn"
    assert status["sources"][0]["ok"] is True
    assert status["sources"][0]["added"] == 1
    # 锁已释放，别的 worker 可以再次抓取
    assert hotspot._try_acquire_crawl_lock("after") is True
    hotspot._release_crawl_lock("after")


def test_crawl_all_records_error_and_clears_running(test_db, monkeypatch):
    config = {
        "settings": {},
        "sources": [{"id": "hn", "name": "HN", "weight": 1.0, "enabled": True}],
    }
    monkeypatch.setattr(hotspot, "load_config", lambda: config)

    def boom(source, settings):
        raise RuntimeError("boom")

    monkeypatch.setattr(hotspot, "crawl_source", boom)

    result = hotspot.crawl_all()

    assert result == {"status": "done", "added": 0}
    status = hotspot.crawl_status()
    assert status["running"] is False
    assert status["finished_at"]
    assert "RuntimeError" in status["error"]
    assert "boom" in status["error"]


def test_crawl_all_does_not_overwrite_running_status_of_other_worker(test_db, monkeypatch):
    assert hotspot._try_acquire_crawl_lock("other-worker") is True
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE crawl_status SET running = 1, started_at = 'other-start', added = 5 WHERE id = 1"
        )
        conn.commit()
    finally:
        conn.close()

    called = []
    monkeypatch.setattr(hotspot, "load_config", lambda: {"settings": {}, "sources": []})
    monkeypatch.setattr(hotspot, "crawl_source", lambda *a, **k: called.append(1) or ([], None, 0, ""))

    result = hotspot.crawl_all()

    assert result == {"status": "running"}
    assert called == []
    status = hotspot.crawl_status()
    assert status["running"] is True
    assert status["started_at"] == "other-start"
    assert status["added"] == 5


def test_recover_crawl_status_clears_stale_running(test_db):
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE crawl_status SET running = 1, started_at = 'stale', error = '' WHERE id = 1"
        )
        conn.commit()
    finally:
        conn.close()

    assert hotspot.recover_crawl_status() is True
    status = hotspot.crawl_status()
    assert status["running"] is False
    assert status["finished_at"]
    assert "中断" in status["error"]
    # 幂等：再次调用不再清理
    assert hotspot.recover_crawl_status() is False


def test_recover_crawl_status_keeps_running_when_lock_held(test_db):
    assert hotspot._try_acquire_crawl_lock("live-worker") is True
    conn = get_connection()
    try:
        conn.execute("UPDATE crawl_status SET running = 1, started_at = 'live' WHERE id = 1")
        conn.commit()
    finally:
        conn.close()

    assert hotspot.recover_crawl_status() is False
    assert hotspot.crawl_status()["running"] is True
    hotspot._release_crawl_lock("live-worker")
