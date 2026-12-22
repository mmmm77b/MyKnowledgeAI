"""数据库备份 / 恢复 / 维护（SQLite 模式）。

- 备份：用 sqlite3 的在线 backup API（一致性快照，不用停服务），存到 data/backups/
- 自动备份：init_db() 跑迁移前，如果库里有数据，先备份一份（升级失败可回退）
- 保留策略：默认只留最近 10 份，老的自动清理
- 恢复：从备份文件覆盖回主库（先备份当前状态，防止误操作）
- VACUUM：压缩碎片（删文档后库文件不会自动变小）

Postgres 模式：这些函数直接返回空/False（PG 有自己的备份手段 pg_dump）。
"""

import sqlite3
import time
from datetime import datetime
from pathlib import Path

from backend import database

BACKUP_DIR = database.DATA_DIR / "backups"
KEEP_BACKUPS = 10


def _is_pg():
    from backend import pg_compat
    return pg_compat.using_postgres()


def backup_now(reason="manual"):
    """做一份一致性备份，返回备份文件路径（失败抛异常）。"""
    if _is_pg():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_reason = "".join(ch for ch in str(reason) if ch.isalnum() or ch in "-_") or "manual"
    path = BACKUP_DIR / f"knowledge-{stamp}-{safe_reason}.db"

    src = sqlite3.connect(str(database.DB_PATH))
    dst = sqlite3.connect(str(path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    _prune()
    return path


def _prune(keep=KEEP_BACKUPS):
    """只留最近 keep 份备份。"""
    files = sorted(BACKUP_DIR.glob("knowledge-*.db"), key=lambda p: p.name)
    for old in files[:-keep] if keep > 0 else []:
        try:
            old.unlink()
        except Exception:
            pass


def list_backups():
    """列出备份文件（新的在前）。"""
    if _is_pg() or not BACKUP_DIR.exists():
        return []
    out = []
    for p in sorted(BACKUP_DIR.glob("knowledge-*.db"), key=lambda x: x.name, reverse=True):
        try:
            st = p.stat()
            out.append({
                "name": p.name,
                "size": st.st_size,
                "created_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            })
        except Exception:
            continue
    return out


def _integrity_ok(path):
    """备份文件完整性检查：PRAGMA integrity_check 返回 ok 才算好（防坏备份覆盖主库）。"""
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            return bool(row and str(row[0]).lower() == "ok")
        finally:
            conn.close()
    except Exception:
        return False


def restore(name):
    """用备份覆盖主库（覆盖前先把当前状态再备份一份）。返回是否成功。"""
    if _is_pg():
        return False
    target = BACKUP_DIR / Path(name).name   # 只允许备份目录内的文件（防路径穿越）
    if not target.exists() or not target.name.startswith("knowledge-"):
        raise FileNotFoundError(f"备份不存在：{name}")
    if not _integrity_ok(target):
        raise ValueError(f"备份文件损坏（integrity_check 未通过），已取消恢复：{name}")

    # 先把当前状态备份一份（万一恢复错了还能回去）
    try:
        backup_now("pre-restore")
    except Exception:
        pass

    src = sqlite3.connect(str(target))
    dst = sqlite3.connect(str(database.DB_PATH))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return True


def vacuum():
    """VACUUM：压缩数据库碎片，返回压缩前后大小（字节）。"""
    if _is_pg():
        return {"before": 0, "after": 0}
    before = database.DB_PATH.stat().st_size if database.DB_PATH.exists() else 0
    conn = sqlite3.connect(str(database.DB_PATH))
    try:
        conn.execute("VACUUM")
    finally:
        conn.close()
    after = database.DB_PATH.stat().st_size if database.DB_PATH.exists() else 0
    return {"before": before, "after": after}
