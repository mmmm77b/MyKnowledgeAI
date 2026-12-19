"""简单限流（进程内，滑窗）。单机够用；多人时应换 Redis 等共享存储。

用法（main.py 里做个 HTTP 中间件）：
    from backend import ratelimit
    allowed, retry_after = ratelimit.check(client_ip)
"""

import os
import threading
import time
from collections import deque

# 每个 IP 在 window 秒内最多 limit 次；都用 env 调（运行时改也生效）
DEFAULT_LIMIT = 120
DEFAULT_WINDOW = 60


def _get_limit():
    """每次读 env（方便测试 / 运行时改）。"""
    try:
        return int(os.environ.get("MKAI_RATE_LIMIT", str(DEFAULT_LIMIT)))
    except ValueError:
        return DEFAULT_LIMIT


def _get_window():
    try:
        return float(os.environ.get("MKAI_RATE_WINDOW", str(DEFAULT_WINDOW)))
    except ValueError:
        return DEFAULT_WINDOW


_lock = threading.Lock()
_hits = {}     # ip -> deque[timestamps]


def check(key, now=None):
    """滑窗计数。允许返回 (True, 0)；超限返回 (False, 建议等待秒数)。"""
    limit = _get_limit()
    if limit <= 0:
        return True, 0

    now = time.time() if now is None else now

    # 设了 MKAI_REDIS_URL → Redis 共享计数；出错自动回退内存
    if redis_url():
        res = _redis_check(key, limit, _get_window(), now)
        if res is not None:
            return res

    window = _get_window()
    with _lock:
        bucket = _hits.setdefault(key, deque())
        # 清掉滑窗之外的
        while bucket and bucket[0] <= now - window:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = int(bucket[0] + window - now) + 1
            return False, max(1, retry_after)
        bucket.append(now)
    return True, 0


def reset():
    """测试用：清空计数。"""
    with _lock:
        _hits.clear()


# ---------------------------------------------------------------- Redis 版
# 设了 MKAI_REDIS_URL → 用 Redis sorted set 做滑窗（多 worker 共享计数）。
# 连不上 Redis / 出错 → 自动回退进程内（不因限流炸掉请求）。

def redis_url():
    return os.environ.get("MKAI_REDIS_URL", "").strip()


def _redis_check(key, limit, window, now, client=None):
    """Redis sorted set 滑窗。返回 (allowed, retry_after) 或 None（出错时）。"""
    import uuid
    try:
        if client is None:
            import redis
            client = redis.Redis.from_url(redis_url(), decode_responses=True,
                                          socket_timeout=3)
        zkey = "mkai:rl:" + str(key)
        pipe = client.pipeline()
        pipe.zremrangebyscore(zkey, 0, now - window)
        pipe.zadd(zkey, {f"{now}:{uuid.uuid4().hex}": now})
        pipe.zcard(zkey)
        pipe.expire(zkey, int(window) + 5)
        results = pipe.execute()
        count = results[2]
        if count > limit:
            # 超限：回滚掉这次 zadd 的分数，给个等待秒数
            client.zremrangebyscore(zkey, now, now)
            oldest = client.zrange(zkey, 0, 0, withscores=True)
            if oldest:
                retry = int(oldest[0][1] + window - now) + 1
                return False, max(1, retry)
            return False, 1
        return True, 0
    except Exception:
        return None


def check_redis(key, now=None, client=None):
    """和 check() 同签名但强制走 Redis（测试用，或给上层调）。"""
    limit = _get_limit()
    if limit <= 0:
        return True, 0
    window = _get_window()
    now = time.time() if now is None else now
    res = _redis_check(key, limit, window, now, client=client)
    if res is None:
        return check(key, now=now)   # Redis 挂了 → 退回本地内存
    return res
