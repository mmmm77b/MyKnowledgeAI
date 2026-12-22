"""一次性迁移：把 chunks.embedding（JSON 文本）回填进 chunk_vec 虚表。

用法：
    .venv\\Scripts\\python.exe scripts\\migrate_vec.py

幂等：只补 chunk_vec 里还没有的 chunk。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlite_vec
from backend.database import get_connection, init_db, vec_available


def main():
    init_db()
    if not vec_available():
        print("sqlite-vec 不可用（没装扩展？），无法回填")
        return 1

    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT c.id AS id, c.embedding AS embedding, COALESCE(d.user_id, 0) AS user_id
            FROM chunks c LEFT JOIN documents d ON d.id = c.document_id
            WHERE c.embedding IS NOT NULL AND c.embedding != ''
              AND c.id NOT IN (SELECT chunk_id FROM chunk_vec)
            """
        ).fetchall()
        print(f"待回填 {len(rows)} 条")
        for row in rows:
            vector = json.loads(row["embedding"])
            conn.execute(
                "INSERT INTO chunk_vec (chunk_id, embedding, user_id) VALUES (?, ?, ?)",
                (row["id"], sqlite_vec.serialize_float32(list(vector)),
                 int(row["user_id"] or 0)),
            )
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM chunk_vec").fetchone()[0]
        print(f"chunk_vec 现有 {total} 条")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
