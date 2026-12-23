"""抓取有限并发（crawl_all 线程池）：并发上限、逐源隔离、错误隔离、Session 线程隔离。"""

import threading
import time

from backend import feeds, hotspot


def test_crawl_max_workers_env_and_bounds(monkeypatch):
    monkeypatch.delenv("MKAI_CRAWL_WORKERS", raising=False)
    assert hotspot.crawl_max_workers() == 3

    monkeypatch.setenv("MKAI_CRAWL_WORKERS", "5")
    assert hotspot.crawl_max_workers() == 5

    monkeypatch.setenv("MKAI_CRAWL_WORKERS", "99")
    assert hotspot.crawl_max_workers() == 8

    for bad in ("0", "-2", "abc", "  "):
        monkeypatch.setenv("MKAI_CRAWL_WORKERS", bad)
        assert hotspot.crawl_max_workers() == 3


def test_crawl_all_runs_sources_concurrently_with_limit(test_db, monkeypatch):
    ids = ["s1", "s2", "s3", "s4", "s5"]
    config = {
        "settings": {},
        "sources": [
            {"id": sid, "name": sid.upper(), "weight": 1.0, "enabled": True}
            for sid in ids
        ],
    }
    monkeypatch.setattr(hotspot, "load_config", lambda: config)
    monkeypatch.delenv("MKAI_CRAWL_WORKERS", raising=False)

    lock = threading.Lock()
    active = {"now": 0, "max": 0, "calls": 0}
    barrier = threading.Barrier(3)
    barrier_errors = []
    health = []
    saved = {}

    class _Item:
        def __init__(self, source_id):
            self.url = f"https://example.com/{source_id}"
            self.title = f"item-{source_id}"
            self.external_id = f"{source_id}-1"

    def fake_crawl(source, settings):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
            active["calls"] += 1
            order = active["calls"]
        if order <= 3:
            try:
                # 上限默认 3：前 3 个源必须同时在跑；串行实现会在这里超时
                barrier.wait(timeout=5)
            except threading.BrokenBarrierError as exc:
                barrier_errors.append(exc)
        try:
            time.sleep(0.05)
            return ([_Item(source["id"])], "rss", 12, "")
        finally:
            with lock:
                active["now"] -= 1

    def fake_save(source, items):
        # 确认每个源拿到的就是自己的条目，没有串源
        assert [item.title for item in items] == [f"item-{source['id']}"]
        added = int(source["id"][1:])
        saved[source["id"]] = saved.get(source["id"], 0) + added
        return added

    def fake_health(source_id, name, weight, backend, ok, latency, error=""):
        with lock:
            health.append((source_id, name, backend, ok, latency, error))

    monkeypatch.setattr(hotspot, "crawl_source", fake_crawl)
    monkeypatch.setattr(hotspot, "save_items", fake_save)
    monkeypatch.setattr(hotspot, "record_health", fake_health)

    result = hotspot.crawl_all()

    assert result == {"status": "done", "added": 15}
    assert active["max"] == 3          # 并发上限 3，不超
    assert not barrier_errors          # 前 3 个源确实同时在跑
    assert active["now"] == 0
    assert saved == {sid: int(sid[1:]) for sid in ids}
    assert sorted(h[0] for h in health) == sorted(ids)
    assert all(
        h[2] == "rss" and h[3] is True and h[4] == 12 and h[5] == ""
        for h in health
    )

    status = hotspot.crawl_status()
    assert status["running"] is False
    assert status["added"] == 15
    assert [entry["id"] for entry in status["sources"]] == ids   # 保持配置顺序
    assert [entry["added"] for entry in status["sources"]] == [1, 2, 3, 4, 5]
    assert all(entry["ok"] and entry["count"] == 1 for entry in status["sources"])
    # 锁已释放，别的 worker 可以再次抓取
    assert hotspot._try_acquire_crawl_lock("after") is True
    hotspot._release_crawl_lock("after")


def test_crawl_all_single_worker_runs_serially_in_order(test_db, monkeypatch):
    monkeypatch.setenv("MKAI_CRAWL_WORKERS", "1")
    config = {
        "settings": {},
        "sources": [
            {"id": "s1", "name": "S1", "weight": 1.0, "enabled": True},
            {"id": "s2", "name": "S2", "weight": 1.0, "enabled": True},
        ],
    }
    monkeypatch.setattr(hotspot, "load_config", lambda: config)
    calls = []

    def fake_crawl(source, settings):
        calls.append((source["id"], threading.current_thread().name))
        return ([], "rss", 3, "")

    monkeypatch.setattr(hotspot, "crawl_source", fake_crawl)
    monkeypatch.setattr(hotspot, "save_items", lambda source, items: 0)
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)

    result = hotspot.crawl_all()

    assert result == {"status": "done", "added": 0}
    assert calls == [("s1", "MainThread"), ("s2", "MainThread")]


def test_crawl_all_isolates_source_exception(test_db, monkeypatch):
    config = {
        "settings": {},
        "sources": [
            {"id": "bad", "name": "Bad", "weight": 1.0, "enabled": True},
            {"id": "good", "name": "Good", "weight": 1.0, "enabled": True},
        ],
    }
    monkeypatch.setattr(hotspot, "load_config", lambda: config)

    class _Item:
        url = "https://example.com/good"
        title = "good-item"
        external_id = "good-1"

    def fake_crawl(source, settings):
        if source["id"] == "bad":
            raise RuntimeError("boom")
        return ([_Item()], "rss", 7, "")

    monkeypatch.setattr(hotspot, "crawl_source", fake_crawl)
    monkeypatch.setattr(hotspot, "save_items", lambda source, items: 1)
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)

    result = hotspot.crawl_all()

    assert result == {"status": "done", "added": 1}
    status = hotspot.crawl_status()
    assert status["running"] is False
    assert status["added"] == 1
    assert "Bad" in status["error"] and "RuntimeError: boom" in status["error"]
    entries = {entry["id"]: entry for entry in status["sources"]}
    assert entries["bad"]["ok"] is False
    assert entries["bad"]["added"] == 0
    assert entries["bad"]["error"] == "RuntimeError: boom"
    assert entries["good"]["ok"] is True
    assert entries["good"]["added"] == 1


def test_feeds_session_is_thread_local():
    main_session = feeds.get_session()
    assert feeds.get_session() is main_session
    other = {}

    def worker():
        other["session"] = feeds.get_session()

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    assert other["session"] is not main_session
