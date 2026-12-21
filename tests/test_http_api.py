"""HTTP 层测试（用 FastAPI TestClient，不联网、不调 Ollama）。

TestClient + with 会触发 app 的 startup/shutdown（init_db、scheduler.start）。
用 test_db fixture 把 DB_PATH 指到临时库。
"""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    # 关掉 playwright/调度：TestClient 的 startup 会启动 scheduler，shutdown 会停
    with TestClient(app) as c:
        yield c


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_root(client):
    assert client.get("/").status_code == 200


def test_documents_empty(client):
    r = client.get("/documents")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 0
    assert data["documents"] == []


def test_document_detail_404(client):
    r = client.get("/documents/999")
    assert r.status_code == 404


def test_stats_shape(client):
    r = client.get("/stats")
    assert r.status_code == 200
    body = r.json()
    for key in ("documents", "chunks", "items", "ingested_items", "today_new", "top_sources"):
        assert key in body


def test_search_empty_query_400(client):
    r = client.get("/search", params={"query": "   "})
    assert r.status_code == 400


def test_search_top_k_out_of_range(client):
    r = client.get("/search", params={"query": "x", "top_k": 999})
    assert r.status_code == 400


def test_chat_empty_question_400(client):
    r = client.post("/chat", json={"question": "   "})
    assert r.status_code == 400


def test_sessions_crud(client):
    # 建会话
    r = client.post("/sessions", json={"title": "t1"})
    assert r.status_code == 200
    sid = r.json()["id"]

    # 列表
    sessions = client.get("/sessions").json()["sessions"]
    assert any(s["id"] == sid for s in sessions)

    # 消息
    assert client.get(f"/sessions/{sid}/messages").json()["messages"] == []

    # 删
    assert client.delete(f"/sessions/{sid}").status_code == 200
    assert client.delete(f"/sessions/{sid}").status_code == 404


def test_sources_impls_and_config(client):
    r = client.get("/sources/impls")
    assert r.status_code == 200
    assert len(r.json()["impls"]) > 0

    r = client.get("/sources/config")
    assert r.status_code == 200
    assert "sources" in r.json()


def test_hotspots_expose_recent_indexing_coverage(client):
    from backend.database import get_connection

    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO documents (filename, content, title) VALUES (?, ?, ?)",
            ("news.txt", "fixture", "news"),
        )
        document_id = cursor.lastrowid
        published_at = datetime.now(timezone.utc).isoformat()
        for index, linked_document in enumerate((document_id, document_id, None)):
            conn.execute(
                """INSERT INTO items
                   (source_id, external_id, title, url, url_hash, published_at, document_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("test", str(index), f"News {index}", f"https://example.test/{index}",
                 str(index), published_at, linked_document),
            )
        conn.commit()

    coverage = client.get("/hotspots?hours=24").json()["coverage"]
    assert coverage == {
        "window_hours": 24,
        "recent_items": 3,
        "indexed_items": 2,
        "indexed_documents": 1,
        "index_rate": 0.6667,
    }


def test_hotspots_empty_window_has_zero_indexing_coverage(client):
    coverage = client.get("/hotspots?hours=24").json()["coverage"]
    assert coverage["recent_items"] == 0
    assert coverage["indexed_items"] == 0
    assert coverage["index_rate"] == 0.0


def test_scheduler_get(client):
    r = client.get("/scheduler")
    assert r.status_code == 200
    body = r.json()
    assert "enabled" in body and "interval_minutes" in body


def test_export_endpoints(client):
    r = client.get("/export")
    assert r.status_code == 200
    assert "documents" in r.json()

    r = client.get("/export/markdown")
    assert r.status_code == 200
    assert "MyKnowledgeAI" in r.text


def test_documents_list_after_insert(client, test_db):
    from backend.database import get_connection

    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO documents (filename, content, title) VALUES (?, ?, ?)",
            ("a.txt", "hello", "标题A"),
        )
        conn.commit()
    finally:
        conn.close()

    data = client.get("/documents").json()
    assert data["total"] == 1
    assert data["documents"][0]["title"] == "标题A"


def test_document_endpoints_include_latest_source_publication_time(client):
    from backend.database import get_connection

    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO documents (filename, content, title) VALUES (?, ?, ?)",
            ("news.txt", "fixture content", "AI 新闻"),
        )
        document_id = cursor.lastrowid
        for index, published_at in enumerate(("2026-12-20T10:00:00+00:00", "2026-12-21T08:30:00+00:00")):
            conn.execute(
                """INSERT INTO items
                   (source_id, external_id, title, url, url_hash, published_at, document_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("test", str(index), "AI 新闻", f"https://example.test/{index}", str(index),
                 published_at, document_id),
            )
        conn.commit()

    listed = client.get("/documents").json()["documents"][0]
    detail = client.get(f"/documents/{document_id}").json()
    expected = "2026-12-21T08:30:00+00:00"
    assert listed["published_at"] == expected
    assert detail["published_at"] == expected


# ---------------------------------------------------------------- 请求 ID / 统一异常 / 分页

def test_response_has_request_id(client):
    r = client.get("/health")
    assert r.headers.get("X-Request-ID")


def test_request_id_echo(client):
    r = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert r.headers.get("X-Request-ID") == "abc123"


def test_error_body_has_detail_and_request_id(client):
    r = client.get("/documents/999")
    assert r.status_code == 404
    body = r.json()
    assert "detail" in body
    assert "request_id" in body


def test_validation_error_shape(client):
    # POST /chat 缺字段 -> 422（RequestValidationError）
    r = client.post("/chat", json={})
    assert r.status_code == 422
    assert "request_id" in r.json()


def test_documents_pagination(client, test_db):
    from backend.database import get_connection

    conn = get_connection()
    try:
        for i in range(5):
            conn.execute(
                "INSERT INTO documents (filename, content, title) VALUES (?, ?, ?)",
                (f"{i}.txt", "x", f"T{i}"),
            )
        conn.commit()
    finally:
        conn.close()

    r = client.get("/documents", params={"limit": 2, "offset": 0})
    body = r.json()
    assert body["total"] == 5
    assert len(body["documents"]) == 2

    r2 = client.get("/documents", params={"limit": 2, "offset": 2})
    assert len(r2.json()["documents"]) == 2

    # 默认 limit=0 = 全部（兼容老调用）
    assert len(client.get("/documents").json()["documents"]) == 5


def test_documents_pagination_bad_params(client):
    assert client.get("/documents", params={"limit": -1}).status_code == 400
    assert client.get("/documents", params={"limit": 999}).status_code == 400


def test_rate_limit_returns_429(client, monkeypatch):
    from backend import ratelimit

    monkeypatch.setenv("MKAI_RATE_LIMIT", "2")
    monkeypatch.setenv("MKAI_RATE_WINDOW", "60")
    ratelimit.reset()
    try:
        # 前两次（本测试内）通过，第三次 429
        codes = [client.get("/health").status_code for _ in range(4)]
        assert 429 in codes
        r = client.get("/health")
        assert r.status_code == 429
        assert "request_id" in r.json()
    finally:
        ratelimit.reset()
        monkeypatch.delenv("MKAI_RATE_LIMIT", raising=False)
