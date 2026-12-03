import pytest

from backend import database


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    db_path = tmp_path / "knowledge.db"
    monkeypatch.setattr(database, "DB_PATH", db_path)
    database.init_db()
    return database
