"""跨进程抓取锁（crawl_lock）的测试。"""

from backend import hotspot


def test_acquire_then_second_fails(test_db):
    assert hotspot._try_acquire_crawl_lock("owner-a") is True
    # 同一个 owner 再抢也不行（锁已被占）
    assert hotspot._try_acquire_crawl_lock("owner-b") is False


def test_release_allows_reacquire(test_db):
    assert hotspot._try_acquire_crawl_lock("owner-a") is True
    hotspot._release_crawl_lock("owner-a")
    assert hotspot._try_acquire_crawl_lock("owner-b") is True


def test_expired_lock_can_be_stolen(test_db):
    from backend.database import get_connection

    assert hotspot._try_acquire_crawl_lock("owner-a") is True
    # 把锁的过期时间改成过去
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE crawl_lock SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = 1"
        )
        conn.commit()
    finally:
        conn.close()

    assert hotspot._try_acquire_crawl_lock("owner-b") is True


def test_release_only_by_owner(test_db):
    assert hotspot._try_acquire_crawl_lock("owner-a") is True
    hotspot._release_crawl_lock("someone-else")   # 不该生效
    assert hotspot._try_acquire_crawl_lock("owner-b") is False
    hotspot._release_crawl_lock("owner-a")
    assert hotspot._try_acquire_crawl_lock("owner-b") is True


def test_crawl_all_skips_when_locked_by_other(test_db, monkeypatch):
    """别人拿着锁时，crawl_all 直接返回 running，且不去调 crawl_source。"""
    assert hotspot._try_acquire_crawl_lock("other-process") is True

    called = []
    monkeypatch.setattr(
        hotspot, "load_config", lambda: {"settings": {}, "sources": []}
    )
    monkeypatch.setattr(
        hotspot, "crawl_source", lambda *a, **k: called.append(1) or ([], None, 0, "")
    )

    result = hotspot.crawl_all()

    assert result == {"status": "running"}
    assert called == []
    # 进程内状态也要回滚，不能一直挂着 running
    assert hotspot.crawl_status()["running"] is False
