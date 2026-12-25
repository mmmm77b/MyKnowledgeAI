"""scheduler（定时抓取）的测试：状态表读写、设置校验、到期判断基础。"""

import pytest

from backend import scheduler


def test_ensure_table_and_default_state(test_db):
    scheduler.ensure_table()
    state = scheduler.get_state()
    assert state["enabled"] is True          # 默认开
    assert state["interval_minutes"] == scheduler.DEFAULT_INTERVAL_MINUTES
    assert state["running"] is False
    assert state["loop_active"] is False


def test_update_settings_valid(test_db):
    state = scheduler.update_settings(enabled=True, interval_minutes=60)
    assert state["interval_minutes"] == 60
    assert state["enabled"] is True
    assert state["next_run_at"] is not None


def test_update_settings_rejects_bad_interval(test_db):
    with pytest.raises(ValueError):
        scheduler.update_settings(interval_minutes=1)       # < MIN
    with pytest.raises(ValueError):
        scheduler.update_settings(interval_minutes=99999)   # > MAX
    with pytest.raises(ValueError):
        scheduler.update_settings(interval_minutes="abc")


def test_disabling_clears_next_run(test_db):
    scheduler.update_settings(enabled=True, interval_minutes=30)
    state = scheduler.update_settings(enabled=False)
    assert state["enabled"] is False
    assert state["next_run_at"] is None
    assert state["seconds_until_next"] is None


def test_mark_run_started_and_finished(test_db):
    scheduler.mark_run_started()
    state = scheduler.get_state()
    assert state["last_run_at"] is not None

    scheduler.mark_run_finished(30)
    state = scheduler.get_state()
    assert state["next_run_at"] is not None
    assert state["last_error"] == ""

    scheduler.mark_run_finished(30, error="boom")
    assert scheduler.get_state()["last_error"] == "boom"


def test_parse_iso_and_garbage():
    assert scheduler._parse("2026-01-01T00:00:00+00:00") is not None
    assert scheduler._parse("not-a-date") is None
    assert scheduler._parse(None) is None


def test_tick_spawns_background_thread_and_returns(monkeypatch):
    """APScheduler tick 不能等 crawl_all（否则每 20s 报 max_instances 跳过）。"""
    import asyncio
    import threading

    state = {"enabled": True, "seconds_until_next": 0, "interval_minutes": 30}
    monkeypatch.setattr(scheduler, "get_state", lambda: state)
    monkeypatch.setattr(scheduler.hotspot, "crawl_status", lambda: {"running": False, "sources": []})
    monkeypatch.setattr(scheduler, "mark_run_started", lambda: None)
    monkeypatch.setattr(scheduler, "mark_run_finished", lambda interval, error="": None)
    done = threading.Event()

    def fake_crawl():
        done.set()
        return {"added": 0}

    monkeypatch.setattr(scheduler.hotspot, "crawl_all", fake_crawl)
    asyncio.run(scheduler._tick())
    assert done.wait(2), "后台抓取线程没有启动"
