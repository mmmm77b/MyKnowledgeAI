"""把 SQLite 的现有数据搬到 Postgres。

用法（先设 MKAI_DB_URL）：
    .venv\\Scripts\\python.exe scripts\\migrate_to_postgres.py
    docker compose exec backend python scripts/migrate_to_postgres.py

做的事：
1. 在 Postgres 里建表（database.init_db() 的 PG 路径 / backend.pg_schema）
2. 把 SQLite 的表逐张 COPY 过去（documents/chunks/sources/items/...）
3. 修 SERIAL 序列（setval 到 max(id)）

注意：sqlite-vec 的 chunk_vec 虚表不迁（Postgres 没有）——chunks.embedding
的 JSON 文本还在，检索自动走全表余弦。
表按外键顺序处理；重复跑是幂等的（ON CONFLICT DO NOTHING）。
"""

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import database, pg_compat

# 按外键依赖顺序（documents → chunks；sessions → messages）
TABLES = [
    "documents", "chunks", "sources", "items", "ingest_tasks",
    "sessions", "messages", "crawl_lock", "scheduler_state",
    "users", "schema_migrations",
]

SERIAL_TABLES = ["documents", "chunks", "sources", "items", "sessions",
                 "messages", "users"]


def main():
    if not pg_compat.using_postgres():
        print("请先设 MKAI_DB_URL=postgresql://用户:密码@主机:5432/库名")
        return 1

    # 1. PG 建表
    database.init_db()

    src = sqlite3.connect(database.DB_PATH)
    src.row_factory = sqlite3.Row
    pg = pg_compat.connect()

    try:
        for table in TABLES:
            cols = [r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            if not cols:
                print("sqlite 没有表:", table, "（跳过）")
                continue
            rows = src.execute(f"SELECT * FROM {table}").fetchall()
            if not rows:
                print(f"{table}: 0 行")
                continue
            col_sql = ", ".join(cols)
            ph = ", ".join("?" for _ in cols)
            sql = (f"INSERT INTO {table} ({col_sql}) VALUES ({ph}) "
                   f"ON CONFLICT DO NOTHING")
            for row in rows:
                pg.execute(sql, tuple(row))
            pg.commit()
            print(f"{table}: {len(rows)} 行 -> Postgres")

        # 3. SERIAL 序列对齐
        for table in SERIAL_TABLES:
            pg.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {table}), 1))"
            )
        pg.commit()
        print("序列已对齐。")
    finally:
        src.close()
        pg.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
