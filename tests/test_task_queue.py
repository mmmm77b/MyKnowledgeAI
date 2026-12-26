"""Redis 任务队列（task_queue）单测 —— 用假 redis 客户端，不需要真 Redis。"""

import pytest

from backend import task_queue


class FakeRedis:
    """只实现 lpush / brpop 的最小假客户端（LRU 不重要）。"""

    def __init__(self):
        self.lists = {}

    def lpush(self, key, value):
        self.lists.setdefault(key, []).insert(0, value)
        return len(self.lists[key])

    def brpop(self, key, timeout=0):
        lst = self.lists.get(key) or []
        if not lst:
            return None
        return (key, lst.pop())

    def lrem(self, key, count, value):
        lst = self.lists.get(key) or []
        n = 0
        i = 0
        while i < len(lst) and n < count:
            if lst[i] == value:
                lst.pop(i)
                n += 1
            else:
                i += 1
        return n

    def lrange(self, key, start, end):
        lst = self.lists.get(key) or []
        if end == -1:
            return list(lst[start:])
        return list(lst[start:end + 1])


def test_enabled_follows_env(monkeypatch):
    monkeypatch.delenv("MKAI_REDIS_URL", raising=False)
    assert task_queue.enabled() is False
    monkeypatch.setenv("MKAI_REDIS_URL", "redis://localhost:6379/0")
    assert task_queue.enabled() is True


def test_enqueue_dequeue_roundtrip(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(task_queue, "_client", lambda: fake)
    task_queue.enqueue("ingest", item_id=1, manual_text="hi", user_id=2)
    job = task_queue.dequeue(timeout=1)
    assert job == {"task": "ingest", "item_id": 1, "manual_text": "hi", "user_id": 2}


def test_dequeue_empty_returns_none(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(task_queue, "_client", lambda: fake)
    assert task_queue.dequeue(timeout=1) is None


def test_dispatch_ingest(monkeypatch):
    from backend import hotspot

    calls = {}
    monkeypatch.setattr(
        hotspot, "_run_ingest",
        lambda item_id, manual_text="", user_id=0, space_id=0: calls.update(
            item_id=item_id, manual_text=manual_text, user_id=user_id, space_id=space_id))

    task_queue.dispatch({"task": "ingest", "item_id": 5, "manual_text": "m", "user_id": 3, "space_id": 7})
    assert calls == {"item_id": 5, "manual_text": "m", "user_id": 3, "space_id": 7}


def test_dispatch_crawl(monkeypatch):
    from backend import hotspot

    called = []
    monkeypatch.setattr(hotspot, "crawl_all", lambda: called.append(1))
    task_queue.dispatch({"task": "crawl"})
    assert called == [1]


def test_dispatch_unknown_task_raises():
    with pytest.raises(ValueError):
        task_queue.dispatch({"task": "nope"})


def test_start_ingest_uses_queue_when_enabled(monkeypatch, test_db):
    from backend import hotspot

    captured = {}
    monkeypatch.setattr(task_queue, "enabled", lambda: True)
    monkeypatch.setattr(task_queue, "enqueue",
                        lambda task, **kw: captured.update(task=task, **kw))

    r = hotspot.start_ingest(999, manual_text="x", user_id=1)
    assert r["status"] == "started"
    assert captured["task"] == "ingest"
    assert captured["item_id"] == 999
    assert captured["user_id"] == 1


def test_start_ingest_uses_thread_when_disabled(monkeypatch, test_db):
    """没配 Redis → 老路径（线程），不会去调 enqueue。"""
    from backend import hotspot

    called = []
    monkeypatch.setattr(task_queue, "enabled", lambda: False)
    monkeypatch.setattr(task_queue, "enqueue", lambda *a, **k: called.append(1))
    monkeypatch.setattr(hotspot, "_run_ingest", lambda *a, **k: None)

    r = hotspot.start_ingest(998, manual_text="", user_id=0)
    assert r["status"] == "started"
    assert called == []


def test_claim_ack_moves_processing(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(task_queue, "_client", lambda: fake)
    task_queue.enqueue("ingest", item_id=1)
    job, raw = task_queue.claim(timeout=1)
    assert job["task"] == "ingest"
    assert len(fake.lists.get(task_queue.PROCESSING_KEY) or []) == 1
    task_queue.ack(raw)
    assert (fake.lists.get(task_queue.PROCESSING_KEY) or []) == []
    assert (fake.lists.get(task_queue.QUEUE_KEY) or []) == []


def test_fail_retries_then_dead_letter(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(task_queue, "_client", lambda: fake)
    task_queue.enqueue("ingest", item_id=2)
    job, raw = task_queue.claim(timeout=1)
    attempts, dead = task_queue.fail(job, raw, "oops")
    assert attempts == 1 and dead is False

    job2, raw2 = task_queue.claim(timeout=1)
    assert job2["_attempts"] == 1
    attempts2, dead2 = task_queue.fail(job2, raw2, "oops2")
    assert attempts2 == 2 and dead2 is False

    job3, raw3 = task_queue.claim(timeout=1)
    attempts3, dead3 = task_queue.fail(job3, raw3, "oops3")
    assert attempts3 == 3 and dead3 is True
    assert len(fake.lists.get(task_queue.DEAD_KEY) or []) == 1
    assert (fake.lists.get(task_queue.QUEUE_KEY) or []) == []


def test_requeue_processing(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(task_queue, "_client", lambda: fake)
    task_queue.enqueue("ingest", item_id=3)
    job, raw = task_queue.claim(timeout=1)
    assert len(fake.lists.get(task_queue.PROCESSING_KEY) or []) == 1
    n = task_queue.requeue_processing()
    assert n == 1
    assert (fake.lists.get(task_queue.PROCESSING_KEY) or []) == []
    job2, _ = task_queue.claim(timeout=1)
    assert job2["item_id"] == 3
