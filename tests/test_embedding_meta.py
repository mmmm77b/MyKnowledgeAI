"""embedding 模型版本化 + 缺向量补偿（migration v25）的测试。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend import embedding_meta
from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_migration_v25_columns_and_meta(test_db):
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(chunks)")]
        row = conn.execute(
            "SELECT model, dim FROM embedding_meta WHERE id = 1").fetchone()
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    finally:
        conn.close()
    assert "vector_status" in cols and "vector_error" in cols
    assert "embedding_meta" in tables
    assert row is not None and row["model"] == "bge-m3" and row["dim"] == 1024
    assert test_db.get_schema_version() >= 25


def test_chunk_service_marks_missing_when_embedding_fails(test_db, monkeypatch):
    from backend import chunk_service

    def boom(texts):
        raise RuntimeError("Ollama down")

    monkeypatch.setattr(chunk_service, "get_embeddings", boom)
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.commit()
    finally:
        conn.close()

    total = chunk_service.save_document_chunks(1, "这是一段用于测试的文本内容。" * 10)
    assert total >= 1
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT vector_status, vector_error, embedding FROM chunks WHERE document_id=1"
        ).fetchall()
    finally:
        conn.close()
    assert all(r["vector_status"] == "missing" for r in rows)
    assert all("Ollama down" in (r["vector_error"] or "") for r in rows)
    assert all(r["embedding"] is None for r in rows)


def test_reindex_missing_vectors_fills_status(test_db, monkeypatch):
    from backend import chunk_service

    # 先造一条 missing 的 chunk
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content, vector_status, vector_error) "
            "VALUES (1, 0, '缺向量的文本', 'missing', 'Ollama down')")
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(chunk_service, "get_embeddings",
                        lambda texts: [[0.1] * 1024 for _ in texts])
    out = chunk_service.reindex_missing_vectors(limit=10)
    assert out["reindexed"] == 1 and out["failed"] == 0

    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT vector_status, vector_error, embedding FROM chunks WHERE document_id=1"
        ).fetchone()
    finally:
        conn.close()
    assert row["vector_status"] == "ok"
    assert row["vector_error"] is None
    assert row["embedding"] is not None


def test_db_status_reports_missing_vectors(client):
    conn = get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content, vector_status) "
            "VALUES (1, 0, 'x', 'missing')")
        conn.commit()
    finally:
        conn.close()
    data = client.get("/db/status").json()
    assert data["missing_vectors"] == 1
    assert data["embedding"]["match"] is True


def test_embedding_meta_check_detects_model_mismatch(test_db, monkeypatch):
    monkeypatch.setenv("MKAI_EMBED_MODEL", "another-model")
    chk = embedding_meta.check()
    assert chk["match"] is False
    assert "another-model" in chk["message"]
    monkeypatch.delenv("MKAI_EMBED_MODEL", raising=False)
    assert embedding_meta.check()["match"] is True


def test_reindex_endpoint_validation(client):
    assert client.post("/db/reindex-vectors", params={"limit": 0}).status_code == 400
    assert client.post("/db/reindex-vectors", params={"limit": 1}).status_code == 200


def test_reindex_endpoint_returns_counts(client, monkeypatch):
    from backend import chunk_service

    seen = {}

    def fake(limit=50):
        seen["limit"] = limit
        return {"reindexed": 2, "failed": 1, "remaining": 1}

    monkeypatch.setattr(chunk_service, "reindex_missing_vectors", fake)
    r = client.post("/db/reindex-vectors", params={"limit": 20})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "reindexed": 2, "failed": 1, "remaining": 1}
    assert seen["limit"] == 20
