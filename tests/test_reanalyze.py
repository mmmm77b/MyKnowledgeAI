"""文档重新生成笔记接口 POST /documents/{id}/reanalyze 的测试（归属、防并发、重投分析）。"""

import pytest
from fastapi.testclient import TestClient

from backend import ingest_pipeline
from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _add_doc(title="文档", content="正文", user_id=0, enrich="done"):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, title, user_id, enrich) "
            "VALUES (?, ?, ?, ?, ?)",
            (title + ".md", content, title, user_id, enrich),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _enrich_state(doc_id):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT enrich, enrich_error FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        return row["enrich"], row["enrich_error"]
    finally:
        conn.close()


class _FakePool:
    def __init__(self, calls):
        self.calls = calls

    def submit(self, fn, *args):
        self.calls.append((fn, args))


def test_reanalyze_resets_enrich_and_submits(client, test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(ingest_pipeline, "_get_pool", lambda: _FakePool(calls))
    doc_id = _add_doc("标题", "文档正文", enrich="done")
    # 先模拟上次失败留下的 error
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE documents SET enrich = 'error', enrich_error = 'old failure' WHERE id = ?",
            (doc_id,),
        )
        conn.commit()
    finally:
        conn.close()

    r = client.post(f"/documents/{doc_id}/reanalyze")
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "document_id": doc_id, "enrich": "pending"}
    assert _enrich_state(doc_id) == ("pending", "")
    assert len(calls) == 1
    fn, args = calls[0]
    assert fn is ingest_pipeline.analyze_document
    assert args == (doc_id, "标题", "文档正文", 0)


def test_reanalyze_rejects_pending_or_running(client, test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(ingest_pipeline, "_get_pool", lambda: _FakePool(calls))
    for state in ("pending", "running"):
        doc_id = _add_doc(title=state, enrich=state)
        r = client.post(f"/documents/{doc_id}/reanalyze")
        assert r.status_code == 409
        assert "分析进行中" in r.json()["detail"]
        assert _enrich_state(doc_id)[0] == state
    assert calls == []


def test_reanalyze_only_owner(client, test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(ingest_pipeline, "_get_pool", lambda: _FakePool(calls))
    other = _add_doc("别人的", enrich="done", user_id=99)
    assert client.post(f"/documents/{other}/reanalyze").status_code == 404
    assert client.post("/documents/99999/reanalyze").status_code == 404
    assert calls == []
