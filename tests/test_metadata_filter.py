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


def _add_news_item(document_id, external_id, published_at):
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO items
               (source_id, external_id, title, url, url_hash, published_at, document_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("test", external_id, external_id, f"https://example.test/{external_id}",
             external_id, published_at, document_id),
        )
        conn.commit()


def test_tags_endpoint_counts_and_user_isolation(client):
    _add_doc("A", summary={"tags": ["RAG", "检索", "RAG"]})
    _add_doc("B", summary={"tags": ["RAG", "Agent"]})
    _add_doc("C", summary={"tags": ["RAG"]}, user_id=9)
    _add_doc("D", summary=None)

    r = client.get("/tags")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    assert body["tags"] == [
        {"tag": "RAG", "count": 2},
        {"tag": "Agent", "count": 1},
        {"tag": "检索", "count": 1},
    ]
    assert client.get("/tags?limit=1").json()["tags"] == [{"tag": "RAG", "count": 2}]
    assert client.get("/tags?limit=0").status_code == 400
    assert client.get("/tags?limit=201").status_code == 400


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


def test_allowed_by_published_time(test_db):
    recent = _add_doc("recent")
    old = _add_doc("old")
    _add_news_item(recent, "recent", "2026-12-20T10:00:00+00:00")
    _add_news_item(old, "old", "2026-12-01T10:00:00+00:00")

    allowed = hybrid_search._allowed_document_ids(
        filters={"published_from": "2026-12-15T00:00:00+00:00"}
    )
    assert allowed == {recent}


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


def test_search_endpoint_uses_relevance_setting(client, monkeypatch):
    from backend import app_settings, main
    captured = {}

    def fake(query, top_k=3, use_rerank=False, user_id=None, filters=None):
        captured["use_rerank"] = use_rerank
        return []

    monkeypatch.setattr(main, "hybrid_search", fake)
    monkeypatch.setattr(app_settings, "use_rerank", lambda: True)

    r = client.get("/search", params={"query": "戚风蛋糕怎么烤不塌？"})

    assert r.status_code == 200
    assert captured["use_rerank"] is True


def test_chat_routes_forward_publication_window(client, monkeypatch):
    from backend import main

    captured = {}

    def fake_answer(question, top_k=3, think=False, history=None, user_id=None, filters=None):
        captured["chat"] = filters
        return {"question": question, "answer": "ok", "sources": [], "citations": []}

    def fake_stream(**kwargs):
        captured["stream"] = kwargs["filters"]
        yield {"type": "sources", "sources": []}
        yield {"type": "token", "text": "ok"}
        yield {"type": "done"}

    monkeypatch.setattr(main, "answer_question", fake_answer)
    monkeypatch.setattr(main, "answer_question_stream", fake_stream)

    chat = client.post("/chat", json={"question": "new news", "published_within_hours": 24})
    stream = client.post("/chat/stream", json={"question": "new news", "published_within_hours": 168})
    assert chat.status_code == 200
    assert stream.status_code == 200
    assert captured["chat"]["published_from"]
    assert captured["stream"]["published_from"]


def test_chat_rejects_invalid_publication_window(client):
    response = client.post(
        "/chat", json={"question": "new news", "published_within_hours": 721}
    )
    assert response.status_code == 400


def test_chat_routes_forward_think_flag(client, monkeypatch):
    from backend import main

    captured = {}

    def fake_answer(question, top_k=3, think=False, **kwargs):
        captured["chat"] = think
        return {"question": question, "answer": "ok", "sources": [], "citations": []}

    def fake_stream(question, top_k=3, think=False, **kwargs):
        captured["stream"] = think
        yield {"type": "sources", "sources": []}
        yield {"type": "token", "text": "ok"}
        yield {"type": "done"}

    monkeypatch.setattr(main, "answer_question", fake_answer)
    monkeypatch.setattr(main, "answer_question_stream", fake_stream)

    assert client.post("/chat", json={"question": "q", "think": True}).status_code == 200
    assert client.post("/chat/stream", json={"question": "q", "think": True}).status_code == 200
    assert captured == {"chat": True, "stream": True}


def test_chat_document_ids_scope_forwarded(client, monkeypatch):
    from backend import main

    captured = {}

    def fake_answer(question, top_k=3, think=False, **kwargs):
        captured["chat"] = kwargs.get("filters")
        return {"question": question, "answer": "ok", "sources": [], "citations": []}

    def fake_stream(question, top_k=3, think=False, **kwargs):
        captured["stream"] = kwargs.get("filters")
        yield {"type": "sources", "sources": []}
        yield {"type": "token", "text": "ok"}
        yield {"type": "done"}

    monkeypatch.setattr(main, "answer_question", fake_answer)
    monkeypatch.setattr(main, "answer_question_stream", fake_stream)

    body = {"question": "q", "document_ids": [3, 1, 3]}
    assert client.post("/chat", json=body).status_code == 200
    assert client.post("/chat/stream", json=body).status_code == 200
    assert captured["chat"]["document_ids"] == [1, 3]
    assert captured["stream"]["document_ids"] == [1, 3]


def test_search_document_ids_filter(test_db):
    from backend import hybrid_search
    from backend.database import get_connection

    conn = get_connection()
    try:
        ids = []
        for title in ("one.md", "two.md", "three.md"):
            cur = conn.execute(
                "INSERT INTO documents (filename, content, user_id, title) VALUES (?, 'x', 0, ?)",
                (title, title),
            )
            ids.append(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    assert hybrid_search._allowed_document_ids(0, {"document_ids": [ids[0], ids[2]]}) == {ids[0], ids[2]}
    assert hybrid_search._allowed_document_ids(0, {"document_ids": str(ids[1])}) == {ids[1]}
