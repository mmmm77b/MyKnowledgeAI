"""用 tenacity 给源后端调用做自动重试（现成开源库，不自己写重试）。"""

import os

from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential


def _max_retries():
    """重试次数（不含首次）：默认 2，MKAI_BACKEND_RETRIES 可调。"""
    raw = (os.environ.get("MKAI_BACKEND_RETRIES") or "").strip()
    try:
        value = int(raw) if raw else 2
    except ValueError:
        value = 2
    return max(0, min(value, 5))


def run_with_retry(func):
    """执行同步函数；异常由 tenacity 指数退避重试（最多 _max_retries 次），最终失败抛出。"""
    retryer = Retrying(
        stop=stop_after_attempt(_max_retries() + 1),
        wait=wait_exponential(multiplier=0.3, max=2),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    return retryer(func)
