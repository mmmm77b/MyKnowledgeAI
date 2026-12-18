"""Redis 任务队列（可选）：把「长任务丢线程」换成「队列 + worker 进程」。

之前：hotspot.start_ingest / crawl_all 用 threading.Thread 跑 —— 进程重启就丢，
多 worker 时各跑各的。设了 MKAI_REDIS_URL 之后：任务 LPUSH 进 Redis 的
mkai:tasks 列表，worker 进程（python -m backend.worker）BRPOP 取出来做。
没设 MKAI_REDIS_URL → 还是原来的线程模式（单机默认，行为不变）。

设计：队列里就是一行 JSON：
    {"task": "ingest", "item_id": 12, "manual_text": "", "user_id": 1}
    {"task": "crawl"}
加新任务 → 在 dispatch() 加一个分支。
"""

import json
import os

QUEUE_KEY = "mkai:tasks"


def redis_url():
    return os.environ.get("MKAI_REDIS_URL", "").strip()


def enabled():
    """有没有配 Redis 队列（MKAI_REDIS_URL 非空）。"""
    return bool(redis_url())


def _client():
    import redis
    return redis.Redis.from_url(redis_url(), decode_responses=True,
                                socket_timeout=30)


def enqueue(task, **kwargs):
    """把任务塞进队列。返回 True。"""
    payload = json.dumps({"task": task, **kwargs}, ensure_ascii=False)
    _client().lpush(QUEUE_KEY, payload)
    return True


def dequeue(timeout=5):
    """BRPOP 取一个任务；超时返回 None。"""
    item = _client().brpop(QUEUE_KEY, timeout=timeout)
    if not item:
        return None
    return json.loads(item[1])


def dispatch(job):
    """执行一个任务（worker 调）。"""
    name = (job or {}).get("task")
    if name == "ingest":
        from backend import hotspot
        hotspot._run_ingest(job.get("item_id"), job.get("manual_text", ""),
                            job.get("user_id", 0))
        return
    if name == "crawl":
        from backend import hotspot
        hotspot.crawl_all()
        return
    raise ValueError(f"未知任务: {name!r}")


def run_worker(poll_timeout=5):
    """worker 主循环：BRPOP → dispatch。"""
    import time

    print(f"[worker] 启动，队列 {QUEUE_KEY} → {redis_url() or '(未配置)'}")
    while True:
        try:
            job = dequeue(timeout=poll_timeout)
        except Exception as exc:          # Redis 暂时不可用 → 等几秒重试
            print("[worker] dequeue 失败:", exc)
            time.sleep(2)
            continue
        if job is None:
            continue
        try:
            dispatch(job)
        except Exception as exc:
            import traceback
            print("[worker] 任务失败:", job.get("task"), exc)
            traceback.print_exc()
