"""定时抓取：APScheduler AsyncIOScheduler 定时 tick + 状态落库。

设计要点：
- 用 APScheduler AsyncIOScheduler 每 20 秒 tick 一次，不再自写 while 循环
- 状态存在 scheduler_state 表：重启后按 last_run_at + interval 推算，
  所以服务停了两小时再起来，会立刻补抓一次，而不是重新等 30 分钟
- tick 每 20 秒检查一次，改配置后最多 20 秒生效，不用重启
- 和手动"立即抓取"共用 hotspot.crawl_all()，靠它内部的 running 标志防撞车
"""

import threading
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from backend import hotspot
from backend.database import get_connection

DEFAULT_INTERVAL_MINUTES = 30
MIN_INTERVAL_MINUTES = 5
MAX_INTERVAL_MINUTES = 24 * 60
POLL_SECONDS = 20

_scheduler = None
_crawl_thread = None
_crawl_lock = threading.Lock()


def _now():
    return datetime.now(timezone.utc)


def _iso(value):
    return value.astimezone(timezone.utc).isoformat()


# ---------------------------------------------------------------- 状态表

def ensure_table():
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduler_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                enabled INTEGER NOT NULL DEFAULT 1,
                interval_minutes INTEGER NOT NULL DEFAULT 30,
                last_run_at TEXT,
                next_run_at TEXT,
                last_error TEXT
            )
            """
        )
        conn.execute("INSERT OR IGNORE INTO scheduler_state (id) VALUES (1)")
        conn.commit()
    finally:
        conn.close()


def _read_row():
    ensure_table()
    conn = get_connection()
    try:
        return conn.execute("SELECT * FROM scheduler_state WHERE id = 1").fetchone()
    finally:
        conn.close()


def _write(**fields):
    if not fields:
        return
    ensure_table()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    conn = get_connection()
    try:
        conn.execute(
            f"UPDATE scheduler_state SET {assignments} WHERE id = 1",
            tuple(fields.values()),
        )
        conn.commit()
    finally:
        conn.close()


def get_state():
    row = _read_row()
    interval = int(row["interval_minutes"] or DEFAULT_INTERVAL_MINUTES)
    enabled = bool(row["enabled"])

    next_run_at = row["next_run_at"]
    # 老数据或刚建表：按 last_run_at 推算一次，避免永远"没有下次"
    if enabled and not next_run_at:
        base = _parse(row["last_run_at"]) or _now()
        next_run_at = _iso(base + timedelta(minutes=interval))
        _write(next_run_at=next_run_at)
        if row["last_run_at"] is None:
            _write(last_run_at=_iso(_now()))

    running = hotspot.crawl_status()["running"]
    seconds = None
    if enabled and next_run_at:
        seconds = max(0, int((_parse(next_run_at) - _now()).total_seconds()))

    return {
        "enabled": enabled,
        "interval_minutes": interval,
        "last_run_at": row["last_run_at"],
        "next_run_at": next_run_at if enabled else None,
        "seconds_until_next": seconds,
        "last_error": row["last_error"],
        "running": running,
        "loop_active": bool(_scheduler is not None and _scheduler.running),
    }


def _parse(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def update_settings(enabled=None, interval_minutes=None):
    state = get_state()

    if interval_minutes is not None:
        try:
            interval_minutes = int(interval_minutes)
        except (TypeError, ValueError):
            raise ValueError("interval_minutes 必须是整数")
        if not (MIN_INTERVAL_MINUTES <= interval_minutes <= MAX_INTERVAL_MINUTES):
            raise ValueError(
                f"interval_minutes 必须在 {MIN_INTERVAL_MINUTES} 到 {MAX_INTERVAL_MINUTES} 之间"
            )
    else:
        interval_minutes = state["interval_minutes"]

    if enabled is None:
        enabled = state["enabled"]

    fields = {
        "enabled": 1 if enabled else 0,
        "interval_minutes": interval_minutes,
    }

    # 改了间隔或重新启用 -> 从"上次运行"重新推算下次时间
    if enabled:
        base = _parse(state["last_run_at"]) or _now()
        next_run = base + timedelta(minutes=interval_minutes)
        if next_run < _now():
            next_run = _now() + timedelta(seconds=5)
        fields["next_run_at"] = _iso(next_run)
    else:
        fields["next_run_at"] = None

    _write(**fields)
    return get_state()


def mark_run_started():
    _write(last_run_at=_iso(_now()))


def mark_run_finished(interval_minutes, error=""):
    _write(
        last_run_at=_iso(_now()),
        next_run_at=_iso(_now() + timedelta(minutes=interval_minutes)),
        last_error=error,
    )


# ---------------------------------------------------------------- 循环

def _run_crawl(interval):
    """后台线程执行一次 crawl_all，完成后更新 scheduler_state 并打印结果。"""
    global _crawl_thread
    try:
        result = hotspot.crawl_all()
        added = int(result.get("added", 0)) if isinstance(result, dict) else 0
        status = hotspot.crawl_status()
        sources = status.get("sources") or []
        total = sum(int(s.get("count") or 0) for s in sources)
        ok = sum(1 for s in sources if s.get("ok"))
        print(f"[scheduler] 定时抓取完成：抓取 {total} 条，新增 {added} 条，成功 {ok}/{len(sources)} 源")
        mark_run_finished(interval)
    except Exception as exc:
        print(f"[scheduler] 定时抓取失败：{exc}")
        mark_run_finished(interval, error=f"{type(exc).__name__}: {exc}")
    finally:
        with _crawl_lock:
            _crawl_thread = None


async def _tick():
    """APScheduler 每 POLL_SECONDS 调一次：到点就派后台线程，立即返回（不占 job 实例）。"""
    global _crawl_thread
    try:
        from backend import document_watch
        document_watch.kick()
    except Exception as exc:
        print(f"[scheduler] 文档 watch 检查失败：{type(exc).__name__}: {exc}")
    try:
        state = get_state()
        if not state["enabled"]:
            return
        if (state["seconds_until_next"] or 0) > 0:
            return
        with _crawl_lock:
            if _crawl_thread is not None and _crawl_thread.is_alive():
                return
        if hotspot.crawl_status()["running"]:
            return
        interval = state["interval_minutes"]
        mark_run_started()
        with _crawl_lock:
            _crawl_thread = threading.Thread(
                target=_run_crawl, args=(interval,), daemon=True, name="scheduler-crawl"
            )
            _crawl_thread.start()
    except Exception as exc:  # 单次 tick 不能死
        print(f"[scheduler] 循环出错：{type(exc).__name__}: {exc}")


def start():
    """在事件循环里启动。必须在 async 上下文中调用。"""
    global _scheduler
    ensure_table()
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = AsyncIOScheduler(timezone=timezone.utc)
    _scheduler.add_job(
        _tick, "interval", seconds=POLL_SECONDS, id="crawl-tick",
        max_instances=1, coalesce=True,
    )
    _scheduler.start()
    print(f"[scheduler] 已启动（APScheduler），检查间隔 {POLL_SECONDS}s")


def stop():
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=False)
        except Exception:
            pass
    _scheduler = None
