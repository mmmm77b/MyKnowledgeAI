"""把本地旧数据（user_id=0）归属给某个已注册用户。

背景：开了 MKAI_AUTH=1 之后，登录用户只能看到 user_id == 自己 的文档/会话。
之前单机时代的数据 user_id 都是 0（本地默认用户）。这个脚本把 user_id=0 的
documents / sessions 改判给指定用户，登录后就能看到。

用法：
    .venv\\Scripts\\python.exe scripts\\claim_local_data.py <username>
    .venv\\Scripts\\python.exe scripts\\claim_local_data.py <username> --dry-run
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.database import get_connection


def main():
    ap = argparse.ArgumentParser(description="把 user_id=0 的旧数据归属给指定用户")
    ap.add_argument("username", help="已注册的用户名")
    ap.add_argument("--dry-run", action="store_true", help="只看，不改")
    args = ap.parse_args()

    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, username FROM users WHERE username = ?", (args.username,)
        ).fetchone()
        if row is None:
            print("找不到用户：", args.username)
            print("先注册（login.html 注册 / POST /auth/register）")
            return 1
        uid = row["id"]

        docs = conn.execute(
            "SELECT COUNT(*) c FROM documents WHERE user_id = 0").fetchone()["c"]
        sess = conn.execute(
            "SELECT COUNT(*) c FROM sessions WHERE user_id = 0").fetchone()["c"]
        print(f"用户 {args.username} (id={uid})：待归属 documents={docs}, sessions={sess}")

        if args.dry_run:
            print("--dry-run：不改")
            return 0

        conn.execute("UPDATE documents SET user_id = ? WHERE user_id = 0", (uid,))
        conn.execute("UPDATE sessions SET user_id = ? WHERE user_id = 0", (uid,))
        conn.commit()
        print("已归属。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
