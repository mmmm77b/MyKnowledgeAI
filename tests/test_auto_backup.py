"""定时自动备份（MKAI_AUTO_BACKUP_HOURS）测试：默认关闭、到期执行、状态记录、PG 跳过、失败不抛错。"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import db_backup
from backend.main import app


@pytest.fixture
def backup_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.delenv("MKAI_AUTO_BACKUP_HOURS", raising=False)
    return tmp_path / "backups"


def _t0():
    return datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)


def test_auto_backup_hours_parsing(monkeypatch):
    assert db_backup.auto_backup_hours() == 0.0
    monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", "24")
    assert db_backup.auto_backup_hours() == 24.0
    monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", "0.5")
    assert db_backup.auto_backup_hours() == 0.5
    for bad in ("0", "-2", "abc", ""):
        monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", bad)
        assert db_backup.auto_backup_hours() == 0.0


def test_auto_backup_disabled_by_default(test_db, backup_dir):
    out = db_backup.auto_backup_if_due(now=_t0())
    assert out == {"ran": False, "reason": "disabled"}
    assert not backup_dir.exists()
    st = db_backup.auto_backup_status()
    assert st["enabled"] is False
    assert st["interval_hours"] == 0.0
    assert st["last_backup"] == ""


def test_auto_backup_runs_when_due_and_records_state(test_db, backup_dir, monkeypatch):
    monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", "2")
    t0 = _t0()
    first = db_backup.auto_backup_if_due(now=t0)
    assert first["ran"] is True and first["reason"] == "done"
    assert first["backup"].endswith("-auto.db")
    files = sorted(backup_dir.glob("knowledge-*.db"))
    assert len(files) == 1

    st = db_backup.auto_backup_status()
    assert st["enabled"] is True and st["interval_hours"] == 2.0
    assert st["last_attempt_at"] == t0.isoformat(timespec="seconds")
    assert st["last_success_at"] == t0.isoformat(timespec="seconds")
    assert st["last_backup"] == first["backup"]
    assert st["last_error"] == ""
    # 状态文件放在备份目录旁边
    assert (backup_dir.parent / db_backup.AUTO_BACKUP_STATE_NAME).exists()

    # 未到期：不重复备份
    later = db_backup.auto_backup_if_due(now=t0 + timedelta(hours=1, minutes=59))
    assert later == {"ran": False, "reason": "not_due"}
    assert len(sorted(backup_dir.glob("knowledge-*.db"))) == 1

    # 到期再跑一份
    second = db_backup.auto_backup_if_due(now=t0 + timedelta(hours=2, seconds=1))
    assert second["ran"] is True and second["reason"] == "done"
    assert len(sorted(backup_dir.glob("knowledge-*.db"))) == 2


def test_auto_backup_skips_postgres(test_db, backup_dir, monkeypatch):
    monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", "1")
    monkeypatch.setattr(db_backup, "_is_pg", lambda: True)
    out = db_backup.auto_backup_if_due(now=_t0())
    assert out == {"ran": False, "reason": "postgres"}
    assert not (backup_dir.parent / db_backup.AUTO_BACKUP_STATE_NAME).exists()


def test_auto_backup_failure_is_recorded_and_retried_next_interval(
        test_db, backup_dir, monkeypatch):
    monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", "1")
    calls = []

    def boom(reason="manual"):
        calls.append(reason)
        raise RuntimeError("disk full")

    monkeypatch.setattr(db_backup, "backup_now", boom)
    t0 = _t0()
    out = db_backup.auto_backup_if_due(now=t0)
    assert out["ran"] is False and out["reason"] == "error"
    assert "disk full" in out["error"]
    assert calls == ["auto"]
    st = db_backup.auto_backup_status()
    assert st["last_attempt_at"] == t0.isoformat(timespec="seconds")
    assert st["last_success_at"] == ""
    assert "disk full" in st["last_error"]

    # 间隔内不重试
    assert db_backup.auto_backup_if_due(now=t0 + timedelta(minutes=30)) == {
        "ran": False, "reason": "not_due"}
    assert calls == ["auto"]
    # 到期后重试（仍然失败，但会再次调用 backup_now("auto")）
    out2 = db_backup.auto_backup_if_due(now=t0 + timedelta(hours=1, seconds=1))
    assert out2["reason"] == "error"
    assert calls == ["auto", "auto"]


def test_db_status_includes_auto_backup(test_db, backup_dir, monkeypatch):
    with TestClient(app) as client:
        data = client.get("/db/status").json()
    assert "auto_backup" in data
    ab = data["auto_backup"]
    for key in ("enabled", "interval_hours", "last_attempt_at", "last_success_at",
                "last_backup", "last_error"):
        assert key in ab
    assert ab["enabled"] is False
    assert ab["last_success_at"] == "" and ab["last_backup"] == "" and ab["last_error"] == ""
    monkeypatch.setenv("MKAI_AUTO_BACKUP_HOURS", "12")
    with TestClient(app) as client:
        data = client.get("/db/status").json()
    assert data["auto_backup"]["enabled"] is True
    assert data["auto_backup"]["interval_hours"] == 12.0
