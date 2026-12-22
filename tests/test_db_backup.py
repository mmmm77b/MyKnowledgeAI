"""数据库备份 / 恢复 / VACUUM 的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import db_backup, database
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_backup_creates_file(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO documents (filename, content) VALUES ('a.txt', 'hello')")
        conn.commit()
    finally:
        conn.close()

    path = db_backup.backup_now("test")
    assert path.exists()
    assert path.name.startswith("knowledge-")


def test_list_backups(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    db_backup.backup_now("t1")
    items = db_backup.list_backups()
    assert len(items) == 1
    assert items[0]["size"] > 0


def test_restore_brings_data_back(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO documents (filename, content) VALUES ('keep.txt', 'x')")
        conn.commit()
    finally:
        conn.close()

    path = db_backup.backup_now("before-change")
    # 备份后删掉数据
    conn = database.get_connection()
    try:
        conn.execute("DELETE FROM documents")
        conn.commit()
    finally:
        conn.close()
    assert database.get_connection().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0

    assert db_backup.restore(path.name) is True
    conn = database.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    finally:
        conn.close()


def test_restore_rejects_unknown_name(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    with pytest.raises(FileNotFoundError):
        db_backup.restore("../../etc/passwd")


def test_restore_rejects_corrupt_backup(test_db, tmp_path, monkeypatch):
    """损坏的备份（integrity_check 不过）要拒绝恢复，主库不动。"""
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO documents (filename, content) VALUES ('keep.txt', 'x')")
        conn.commit()
    finally:
        conn.close()

    path = db_backup.backup_now("good")
    path.write_bytes(b"not a sqlite db")
    with pytest.raises(ValueError):
        db_backup.restore(path.name)

    conn = database.get_connection()
    try:
        n = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    finally:
        conn.close()
    assert n == 1


def test_restore_corrupt_endpoint_returns_400(client, test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    db_backup.backup_now("good")
    name = db_backup.list_backups()[0]["name"]
    (tmp_path / "backups" / name).write_bytes(b"corrupt")
    r = client.post("/db/restore", json={"name": name})
    assert r.status_code == 400


def test_backup_endpoints(client, test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(db_backup, "BACKUP_DIR", tmp_path / "backups")
    r = client.post("/db/backup")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    lst = client.get("/db/backups").json()["backups"]
    assert len(lst) == 1
    name = lst[0]["name"]
    assert client.post("/db/restore", json={"name": name}).status_code == 200
    assert client.post("/db/restore", json={"name": "nope.db"}).status_code == 404
