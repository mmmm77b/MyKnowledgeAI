"""Postgres 兼容层（pg_compat）单测：方言翻译 + 行对象风格。不需要真 PG。"""

from backend import pg_compat


def test_using_postgres_from_env(monkeypatch):
    monkeypatch.delenv("MKAI_DB_URL", raising=False)
    assert pg_compat.using_postgres() is False
    monkeypatch.setenv("MKAI_DB_URL", "postgresql://u:p@host:5432/db")
    assert pg_compat.using_postgres() is True


def test_translate_placeholders():
    s = pg_compat.translate_sql("SELECT * FROM documents WHERE id = ? AND user_id = ?")
    assert s == "SELECT * FROM documents WHERE id = %s AND user_id = %s"


def test_translate_insert_or_ignore():
    s = pg_compat.translate_sql(
        "INSERT OR IGNORE INTO items (a, b) VALUES (?, ?)")
    assert "INSERT OR IGNORE" not in s
    assert s.rstrip().endswith("ON CONFLICT DO NOTHING")
    assert "%s" in s


def test_translate_insert_or_replace_schema_migrations():
    s = pg_compat.translate_sql(
        "INSERT OR REPLACE INTO schema_migrations (version, name) VALUES (?, ?)")
    assert "schema_migrations" in s
    assert "ON CONFLICT (version) DO UPDATE" in s


def test_translate_date_now():
    s = pg_compat.translate_sql(
        "SELECT COUNT(*) c FROM documents WHERE user_id = ? AND date(created_at) = date('now')")
    assert "created_at::date = CURRENT_DATE" in s
    assert "%s" in s


def test_pg_row_supports_str_and_int_index():
    r = pg_compat.PgRow({"id": 7, "name": "x"})
    assert r["id"] == 7
    assert r[0] == 7 and r[1] == "x"
    assert dict(r) == {"id": 7, "name": "x"}


def test_vec_available_false_in_pg_mode(monkeypatch):
    from backend import database

    monkeypatch.setenv("MKAI_DB_URL", "postgresql://u:p@h:5432/d")
    assert database.vec_available() is False
