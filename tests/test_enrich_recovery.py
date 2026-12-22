"""enrich 线程池化 + 启动恢复（round 62）的测试。"""

from backend import ingest_pipeline
from backend.database import get_connection


class _FakePool:
    def __init__(self):
        self.calls = []

    def submit(self, fn, *args):
        self.calls.append((fn, args))


def test_start_analyze_submits_to_pool(test_db, monkeypatch):
    fake = _FakePool()
    monkeypatch.setattr(ingest_pipeline, "_get_pool", lambda: fake)
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'a.txt', 'body')")
        conn.commit()
    finally:
        conn.close()

    ingest_pipeline.start_analyze(1, "t", "content", 0)
    assert len(fake.calls) == 1
    fn, args = fake.calls[0]
    assert fn is ingest_pipeline.analyze_document
    assert args == (1, "t", "content", 0)


def test_recover_enrich_tasks_resubmits_running_and_pending(test_db, monkeypatch):
    fake = _FakePool()
    monkeypatch.setattr(ingest_pipeline, "_get_pool", lambda: fake)
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content, enrich, title) "
                     "VALUES (1, 'a.txt', 'body1', 'running', 't1')")
        conn.execute("INSERT INTO documents (id, filename, content, enrich, title) "
                     "VALUES (2, 'b.txt', 'body2', 'pending', 't2')")
        conn.execute("INSERT INTO documents (id, filename, content, enrich, title) "
                     "VALUES (3, 'c.txt', 'body3', 'done', 't3')")
        conn.commit()
    finally:
        conn.close()

    n = ingest_pipeline.recover_enrich_tasks()
    assert n == 2
    assert len(fake.calls) == 2

    conn = get_connection()
    try:
        states = {r[0]: r[1] for r in conn.execute(
            "SELECT id, enrich FROM documents").fetchall()}
    finally:
        conn.close()
    assert states[1] == "pending" and states[2] == "pending" and states[3] == "done"


def test_pool_bounded_max_workers():
    assert ingest_pipeline.ENRICH_MAX_WORKERS == 2
