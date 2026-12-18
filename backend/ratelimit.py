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

    window = _get_window()
    now = time.time() if now is None else now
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
