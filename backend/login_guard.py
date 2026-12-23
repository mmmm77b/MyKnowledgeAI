"""登录失败限流：同一用户名连续失败达到阈值 → 锁定一段时间。

默认进程内计数；设了 MKAI_REDIS_URL 时用 Redis 共享计数（多 worker 共用），
Redis 出错自动回退进程内。阈值与锁定时长可用环境变量调整：
- MKAI_LOGIN_MAX_FAILS：最大连续失败次数（默认 5，合法 1..100）
- MKAI_LOGIN_LOCK_SECONDS：锁定时长秒数（默认 600，合法 1..86400）
"""

import math
import os
import threading
import time

DEFAULT_MAX_FAILS = 5
DEFAULT_LOCK_SECONDS = 600  # 10 分钟

_lock = threading.Lock()
_failures = {}  # username -> {"count": n, "last": unix_ts}


def _env_positive_int(name, default, upper):
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if 1 <= value <= upper:
        return value
    return default


def max_fails():
    return _env_positive_int("MKAI_LOGIN_MAX_FAILS", DEFAULT_MAX_FAILS, 100)


def lock_seconds():
    return _env_positive_int("MKAI_LOGIN_LOCK_SECONDS", DEFAULT_LOCK_SECONDS, 86400)


def redis_url():
    return os.environ.get("MKAI_REDIS_URL", "").strip()


def _clean(username):
    return str(username or "").strip()


def _redis_client():
    import redis
    return redis.Redis.from_url(redis_url(), decode_responses=True, socket_timeout=3)


def _redis_key(username):
    return "mkai:login:fail:" + username


def _redis_can_attempt(key):
    """Redis 共享计数：成功返回 bool，异常/不可用返回 None（调用方回退内存）。"""
    try:
        client = _redis_client()
        raw = client.get(_redis_key(key))
        return int(raw or 0) < max_fails()
    except Exception:
        return None


def _redis_record_fail(key):
    try:
        client = _redis_client()
        client.incr(_redis_key(key))
        client.expire(_redis_key(key), lock_seconds())
        return True
    except Exception:
        return None


def _redis_clear(key):
    try:
        client = _redis_client()
        client.delete(_redis_key(key))
        return True
    except Exception:
        return None


def _redis_remaining(key):
    try:
        client = _redis_client()
        raw = client.get(_redis_key(key))
        if int(raw or 0) < max_fails():
            return 0
        ttl = int(client.ttl(_redis_key(key)) or 0)
        return ttl if ttl > 0 else max(1, lock_seconds())
    except Exception:
        return None


def can_attempt(username: str, now=None) -> bool:
    key = _clean(username)
    if not key:
        return True
    now = time.time() if now is None else now
    if redis_url():
        res = _redis_can_attempt(key)
        if res is not None:
            return res
    with _lock:
        rec = _failures.get(key)
        if not rec:
            return True
        if now - rec["last"] >= lock_seconds():
            del _failures[key]
            return True
        return rec["count"] < max_fails()


def record_fail(username: str, now=None):
    key = _clean(username)
    if not key:
        return
    now = time.time() if now is None else now
    if redis_url():
        if _redis_record_fail(key) is not None:
            return
    with _lock:
        rec = _failures.get(key)
        if rec and now - rec["last"] < lock_seconds():
            rec["count"] += 1
            rec["last"] = now
        else:
            _failures[key] = {"count": 1, "last": now}


def clear(username: str):
    """登录成功 → 清除失败记录。"""
    key = _clean(username)
    if not key:
        return
    if redis_url():
        if _redis_clear(key) is not None:
            return
    with _lock:
        _failures.pop(key, None)


def remaining_lock(username: str, now=None) -> int:
    """剩余锁定秒数；未锁定返回 0。"""
    key = _clean(username)
    if not key:
        return 0
    now = time.time() if now is None else now
    if redis_url():
        res = _redis_remaining(key)
        if res is not None:
            return res
    with _lock:
        rec = _failures.get(key)
        if not rec or rec["count"] < max_fails():
            return 0
        remain = rec["last"] + lock_seconds() - now
        return max(1, math.ceil(remain)) if remain > 0 else 0


def reset():
    """测试用：清空进程内失败记录。"""
    with _lock:
        _failures.clear()
