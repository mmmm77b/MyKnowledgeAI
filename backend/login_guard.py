"""登录失败限流（进程内）：同一用户名 5 次失败 → 锁 10 分钟。"""

import time
import threading

MAX_FAILS = 5
LOCK_SECONDS = 600  # 10 分钟

_lock = threading.Lock()
_failures = {}  # username → {"count": n, "last": unix_ts}


def can_attempt(username: str) -> bool:
    with _lock:
        rec = _failures.get(username)
        if not rec:
            return True
        if time.time() - rec["last"] > LOCK_SECONDS:
            del _failures[username]
            return True
        return rec["count"] < MAX_FAILS


def record_fail(username: str):
    with _lock:
        rec = _failures.get(username)
        if rec and time.time() - rec["last"] < LOCK_SECONDS:
            rec["count"] += 1
            rec["last"] = time.time()
        else:
            _failures[username] = {"count": 1, "last": time.time()}


def clear(username: str):
    """登录成功 → 清除失败记录。"""
    with _lock:
        _failures.pop(username, None)