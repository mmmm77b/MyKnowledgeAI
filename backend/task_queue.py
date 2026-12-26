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
PROCESSING_KEY = "mkai:tasks:processing"   # 已取出、未确认的任务（崩溃可回收）
DEAD_KEY = "mkai:tasks:dead"               # 重试用尽仍失败的任务
MAX_ATTEMPTS = 3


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


def claim(timeout=5):
    """BRPOP 取一个任务，同时放进 processing 列表（未确认）→ (job, raw)。

    与 dequeue 的区别：取出不会丢（worker 崩溃后可由 requeue_processing 回收）。
    超时返回 (None, None)。
    """
    client = _client()
    item = client.brpop(QUEUE_KEY, timeout=timeout)
    if not item:
        return None, None
    raw = item[1]
    try:
        client.lpush(PROCESSING_KEY, raw)
    except Exception:
        pass
    try:
        job = json.loads(raw)
    except Exception:
        job = None
    return job, raw


def ack(raw):
    """任务成功 → 从 processing 移除（确认）。"""
    try:
        _client().lrem(PROCESSING_KEY, 1, raw)
    except Exception:
        pass


def fail(job, raw, error=""):
    """任务失败 → 重试（最多 MAX_ATTEMPTS）或进死信队列。返回 (attempts, dead)。"""
    attempts = int((job or {}).get("_attempts") or 0) + 1
    payload = dict(job or {})
    payload["_attempts"] = attempts
    payload["_error"] = str(error)[:300]
    try:
        client = _client()
        try:
            client.lrem(PROCESSING_KEY, 1, raw)
        except Exception:
            pass
        raw2 = json.dumps(payload, ensure_ascii=False)
        if attempts < MAX_ATTEMPTS:
            client.lpush(QUEUE_KEY, raw2)
        else:
            client.lpush(DEAD_KEY, raw2)
    except Exception:
        pass
    return attempts, attempts >= MAX_ATTEMPTS


def requeue_processing():
    """启动时把上次崩溃残留的 processing 任务搬回 queue。返回条数。"""
    client = _client()
    items = client.lrange(PROCESSING_KEY, 0, -1) or []
    for raw in items:
        client.lpush(QUEUE_KEY, raw)
        client.lrem(PROCESSING_KEY, 1, raw)
    return len(items)


def dispatch(job):
    """执行一个任务（worker 调）。"""
    name = (job or {}).get("task")
    if name == "ingest":
        from backend import hotspot
        hotspot._run_ingest(job.get("item_id"), job.get("manual_text", ""),
                            job.get("user_id", 0), job.get("space_id", 0))
        return
    if name == "crawl":
        from backend import hotspot
        hotspot.crawl_all()
        return
    raise ValueError(f"未知任务: {name!r}")


def run_worker(poll_timeout=5):
    """worker 主循环：claim → dispatch → ack（成功）/ fail（重试→死信）。"""
    import time

    print(f"[worker] 启动，队列 {QUEUE_KEY} → {redis_url() or '(未配置)'}")
    try:
        n = requeue_processing()
        if n:
            print(f"[worker] 启动时回收 {n} 个上次未确认的任务")
    except Exception as exc:
        print("[worker] 回收 processing 失败:", exc)
    while True:
        try:
            job, raw = claim(timeout=poll_timeout)
        except Exception as exc:          # Redis 暂时不可用 → 等几秒重试
            print("[worker] dequeue 失败:", exc)
            time.sleep(2)
            continue
        if job is None and raw is None:
            continue
        if job is None:                   # 坏 JSON → 进死信，别堵队列
            fail({}, raw, "bad json")
            continue
        try:
            dispatch(job)
            ack(raw)
        except Exception as exc:
            import traceback
            print("[worker] 任务失败:", job.get("task"), exc)
            traceback.print_exc()
            try:
                fail(job, raw, exc)
            except Exception:
                pass
