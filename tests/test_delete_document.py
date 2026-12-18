from types import SimpleNamespace

from fastapi import HTTPException

from backend import main

# 没开鉴权时 request.state 上没有 user -> _uid() 返回 0（本地默认用户）
REQ = SimpleNamespace(state=SimpleNamespace())


def test_delete_document_removes_chunks_and_unlinks_items(test_db, monkeypatch):
    monkeypatch.setattr(main, "get_connection", test_db.get_connection)
    with test_db.get_connection() as conn:
        doc_id = conn.execute(
            "INSERT INTO documents (filename, content) VALUES (?, ?)",
            ("sample", "body"),
        ).lastrowid
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (?, ?, ?)",
            (doc_id, 0, "body"),
        )
        conn.execute(
            """INSERT INTO items
               (source_id, external_id, title, url, url_hash, published_at, document_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("sample", "one", "title", "https://example.com", "hash", "2026-01-01T00:00:00+00:00", doc_id),
        )

    assert main.delete_document(doc_id, REQ) == {"ok": True, "deleted": doc_id}
    with test_db.get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
        assert conn.execute("SELECT document_id FROM items").fetchone()[0] is None


def test_delete_missing_document_returns_404(test_db, monkeypatch):
    monkeypatch.setattr(main, "get_connection", test_db.get_connection)

    try:
        main.delete_document(999, REQ)
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("缺失文档应返回 404")
