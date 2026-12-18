"""schema 版本化（schema_migrations + MIGRATIONS）的测试。"""

from backend import database


def test_init_db_records_baseline_version(test_db):
    database.init_db()
    assert database.get_schema_version() >= 1
    conn = database.get_connection()
    try:
        rows = conn.execute("SELECT version, name FROM schema_migrations").fetchall()
        versions = [r[0] for r in rows]
        assert 1 in versions
    finally:
        conn.close()


def test_init_db_is_idempotent(test_db):
    database.init_db()
    database.init_db()
    conn = database.get_connection()
    try:
        n = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        assert n == len(database.MIGRATIONS)
    finally:
        conn.close()


def test_get_schema_version_before_init_returns_0(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "empty.db")
    assert database.get_schema_version() == 0


def test_migrations_list_is_ordered(test_db):
    versions = [v for v, _, _ in database.MIGRATIONS]
    assert versions == sorted(versions)
    assert len(set(versions)) == len(versions)
