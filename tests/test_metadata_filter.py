"""元数据过滤（tag / date / source）的测试。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend import hybrid_search
from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _add_doc(title, summary=None, created_at=None, source_url=None, user_id=0):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, title, summary, created_at, source_url, user_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title + ".md", "content", title,
             json.dumps(summary) if summary is not None else None,
             created_at or "2026-12-01 00:00:00", source_url, user_id))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def test_allowed_by_tag(test_db):
    a = _add_doc("A", summary={"tags": ["RAG", "检索"]})
    _add_doc("B", summary={"tags": ["其他"]})
    allowed = hybrid_search._allowed_document_ids(filters={"tag": "rag"})
    assert allowed == {a}


def test_allowed_by_date(test_db):
    a = _add_doc("A", created_at="2026-12-01 09:00:00")
    b = _add_doc("B", created_at="2026-12-15 09:00:00")
    assert hybrid_search._allowed_document_ids(filters={"date_from": "2026-12-10"}) == {b}
    assert hybrid_search._allowed_document_ids(filters={"date_to": "2026-12-05"}) == {a}


def test_allowed_by_source(test_db):
    a = _add_doc("A", source_url="https://www.qbitai.com/post/1")
    _add_doc("B", source_url="https://example.com/x")
    assert hybrid_search._allowed_document_ids(filters={"source": "qbitai.com"}) == {a}


def test_empty_filters_returns_none(test_db):
    assert hybrid_search._allowed_document_ids(filters=None) is None
    assert hybrid_search._allowed_document_ids(filters={}) is None
    assert hybrid_search._allowed_document_ids(filters={"tag": ""}) is None


def test_hybrid_search_applies_filters(monkeypatch, test_db):
    a = _add_doc("A", summary={"tags": ["rag"]})
    b = _add_doc("B", summary={"tags": ["other"]})

    def fake_keyword(q, top_k=5, user_id=None):
        return [{"chunk_id": 1, "document_id": a, "content": "a", "score": 1.0},
                {"chunk_id": 2, "document_id": b, "content": "b", "score": 0.9}]

    def fake_vector(q, top_k=5, user_id=None):
        return [{"chunk_id": 1, "document_id": a, "content": "a", "score": 0.8}]

    monkeypatch.setattr(hybrid_search, "keyword_search", fake_keyword)
    monkeypatch.setattr(hybrid_search, "vector_search", fake_vector)

    out = hybrid_search.hybrid_search("q", top_k=3, filters={"tag": "rag"})
    assert out and all(r["document_id"] == a for r in out)


def test_search_endpoint_accepts_filters(client, monkeypatch):
    from backend import main

    captured = {}

    def fake(query, top_k=3, use_rerank=False, user_id=None, filters=None):
        captured["filters"] = filters
        return []

    monkeypatch.setattr(main, "hybrid_search", fake)
    r = client.get("/search", params={"query": "x", "tag": "rag", "source": "qbitai.com"})
    assert r.status_code == 200
    assert captured["filters"] == {"tag": "rag", "source": "qbitai.com"}
