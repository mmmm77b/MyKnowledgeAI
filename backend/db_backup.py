"""数据库备份 / 恢复 / 维护（SQLite 模式）。

- 备份：用 sqlite3 的在线 backup API（一致性快照，不用停服务），存到 data/backups/
- 自动备份：init_db() 跑迁移前，如果库里有数据，先备份一份（升级失败可回退）
- 保留策略：默认只留最近 10 份，老的自动清理
- 恢复：从备份文件覆盖回主库（先备份当前状态，防止误操作）
- VACUUM：压缩碎片（删文档后库文件不会自动变小）

Postgres 模式：这些函数直接返回空/False（PG 有自己的备份手段 pg_dump）。
"""

import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from backend import database

BACKUP_DIR = database.DATA_DIR / "backups"
KEEP_BACKUPS = 10
AUTO_BACKUP_STATE_NAME = "auto_backup_state.json"


def auto_backup_hours():
    """定时自动备份间隔（小时）：MKAI_AUTO_BACKUP_HOURS > 0 开启，否则/非法=关闭。"""
    raw = (os.environ.get("MKAI_AUTO_BACKUP_HOURS") or "").strip()
    if not raw:
        return 0.0
    try:
        hours = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return hours if hours > 0 else 0.0


def _auto_state_path():
    """状态文件放在备份目录旁边（默认 data/auto_backup_state.json；测试可改 BACKUP_DIR 隔离）。"""
    return BACKUP_DIR.parent / AUTO_BACKUP_STATE_NAME


def load_auto_state():
    try:
        data = json.loads(_auto_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_auto_state(state):
    path = _auto_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state or {}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def auto_backup_status():
    """自动备份配置与最近一次状态（给 /db/status 用，不包含任何敏感信息）。"""
    hours = auto_backup_hours()
    st = load_auto_state()
    return {
        "enabled": hours > 0,
        "interval_hours": hours,
        "last_attempt_at": st.get("last_attempt_at") or "",
        "last_success_at": st.get("last_success_at") or "",
        "last_backup": st.get("last_backup") or "",
        "last_error": st.get("last_error") or "",
    }


def _parse_iso(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def auto_backup_if_due(now=None):
    """定时自动备份检查：到期就 backup_now("auto")。

    返回 {"ran": bool, "reason": ...}。不抛错（后台循环靠它保活）：
    - disabled：MKAI_AUTO_BACKUP_HOURS 未配置/<=0
    - postgres：PG 模式跳过（用 pg_dump）
    - not_due：距上次尝试不足间隔
    - done / error：本次已尝试（成功/失败都在状态文件记录）
    """
    hours = auto_backup_hours()
    if hours <= 0:
        return {"ran": False, "reason": "disabled"}
    if _is_pg():
        return {"ran": False, "reason": "postgres"}
    now = now or datetime.now(timezone.utc)
    st = load_auto_state()
    last = _parse_iso(st.get("last_attempt_at"))
    if last is not None:
        elapsed = (now - last).total_seconds()
        if elapsed < hours * 3600:
            return {"ran": False, "reason": "not_due"}
    stamp = now.isoformat(timespec="seconds")
    st["last_attempt_at"] = stamp
    try:
        path = backup_now("auto")
        st["last_success_at"] = stamp
        st["last_backup"] = path.name if path else ""
        st["last_error"] = ""
        save_auto_state(st)
        return {"ran": True, "reason": "done", "backup": st["last_backup"]}
    except Exception as exc:
        st["last_error"] = f"{type(exc).__name__}: {exc}"
        save_auto_state(st)
        return {"ran": False, "reason": "error", "error": st["last_error"]}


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
    counter = 2
    while path.exists():
        # 同一秒内多次备份（如自动备份紧挨手动备份）不覆盖已有文件
        path = BACKUP_DIR / f"knowledge-{stamp}-{safe_reason}-{counter}.db"
        counter += 1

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
