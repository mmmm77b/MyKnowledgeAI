"""Postgres 兼容层：让 get_connection() 在设了 MKAI_DB_URL 时返回「像 sqlite3.Connection」的对象。

为什么要有这层：backend 里 90+ 处 SQL 都是 sqlite3 风格（``conn.execute("... ?", (..))``）。
为了不改那 90 处，这层做适配：

- 占位符 ``?`` → psycopg 的 ``%s``
- 返回的行是 dict（可以 row["col"]、row[0]、dict(row)）
- cursor.lastrowid（psycopg 的 cursor 有；没有就 SELECT lastval()）
- conn.commit() / ``with conn:`` 提交语义跟 sqlite3 一样

方言转换（translate_sql）只处理我们用到的几种：
- ``INSERT OR IGNORE INTO ...`` → ``INSERT INTO ... ON CONFLICT DO NOTHING``
- ``INSERT OR REPLACE INTO schema_migrations ...`` → ``ON CONFLICT (version) DO UPDATE ...``
- ``date(created_at) = date('now')`` → ``created_at::date = CURRENT_DATE``

注意：sqlite-vec 的 chunk_vec 虚表在 Postgres 没有对应（没上 pgvector）——
vec_available() 在 PG 模式返回 False → 检索自动走全表余弦（_scan_search）。
"""

import os

SQLITE_MARKERS = ("?",)


def db_url():
    """设了 MKAI_DB_URL → 用 Postgres；没设 → 继续 SQLite（默认）。"""
    return os.environ.get("MKAI_DB_URL", "").strip()


def using_postgres():
    return bool(db_url())


class PgRow(dict):
    """sqlite3.Row 风格：row["col"] / row[0] 都行。"""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return dict.__getitem__(self, key)


def translate_sql(sql):
    """把 sqlite 风格 SQL 翻成 psycopg 能跑的（只改我们有把握的几种）。"""
    s = sql.replace("?", "%s")

    stripped = s.lstrip().upper()
    if stripped.startswith("INSERT OR IGNORE INTO"):
        s = s.replace("INSERT OR IGNORE INTO", "INSERT INTO", 1)
        s = s.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    elif stripped.startswith("INSERT OR REPLACE INTO SCHEMA_MIGRATIONS"):
        s = s.replace("INSERT OR REPLACE INTO schema_migrations",
                      "INSERT INTO schema_migrations", 1)
        s = s.rstrip().rstrip(";") + " ON CONFLICT (version) DO UPDATE SET name = EXCLUDED.name"

    s = s.replace("date(created_at) = date('now')", "created_at::date = CURRENT_DATE")
    return s


class PgCursor:
    """包一层 psycopg 的 cursor，接口对齐 sqlite3.Cursor 的常用面。"""

    def __init__(self, conn, cur):
        self._conn = conn
        self._cur = cur

    @property
    def lastrowid(self):
        v = getattr(self._cur, "lastrowid", None)
        if v:
            return v
        try:
            # dict_row 工厂 → fetchone() 是 dict；取第一列
            self._cur.execute("SELECT LASTVAL()")
            row = self._cur.fetchone()
            if row is None:
                return None
            if isinstance(row, dict):
                return list(row.values())[0]
            return row[0]
        except Exception:
            return None

    @property
    def rowcount(self):
        return self._cur.rowcount

    def fetchone(self):
        r = self._cur.fetchone()
        return PgRow(r) if r is not None else None

    def fetchall(self):
        return [PgRow(r) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    """psycopg 连接的薄包装，接口对齐 sqlite3.Connection 的常用面。"""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=None):
        cur = self._conn.cursor()
        cur.execute(translate_sql(sql), tuple(params) if params else None)
        return PgCursor(self._conn, cur)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        return False


def connect(url=None):
    """建一个 Postgres 连接（psycopg3，dict_row）。"""
    from psycopg.rows import dict_row
    import psycopg

    conn = psycopg.connect(url or db_url(), row_factory=dict_row)
    return PgConnection(conn)
