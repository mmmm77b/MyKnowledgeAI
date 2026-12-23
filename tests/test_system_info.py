"""/system/info 端点（监控/升级检查）测试。"""

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_system_info(client, test_db):
    r = client.get("/system/info")
    assert r.status_code == 200
    data = r.json()
    assert data["app_version"] == "0.1.0"
    assert data["schema_latest"] == max(v for v, _, _ in test_db.MIGRATIONS)
    assert data["schema_version"] == data["schema_latest"]
    assert data["pending_migrations"] == []
    assert data["uptime_seconds"] >= 0
    assert data["python"]
    assert data["platform"]
    assert data["data_dir"]


def test_system_info_pending_migrations(test_db, monkeypatch):
    """落后一个版本时 pending_migrations 能列出来。"""
    import sqlite3
    from backend.database import get_connection
    conn = get_connection()
    try:
        conn.execute("DELETE FROM schema_migrations WHERE version = ("
                     "SELECT MAX(version) FROM schema_migrations)")
        conn.commit()
    finally:
        conn.close()
    from backend.main import system_info
    info = system_info()
    assert info["pending_migrations"] == [max(v for v, _, _ in test_db.MIGRATIONS)]
    assert info["schema_version"] < info["schema_latest"]
