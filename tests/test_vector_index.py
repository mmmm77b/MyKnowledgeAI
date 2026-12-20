"""sqlite-vec 向量索引的测试（不联网）。"""

import sqlite_vec
from backend import database, retryeval, chunk_service


def _mk_vec(*values):
    import math
    v = list(values) + [0.0] * (database.VECTOR_DIMENSION - len(values))
    return v


def _serialize(v):
    return sqlite_vec.serialize_float32(v)


def test_vec_extension_loads(test_db):
    conn = database.get_connection()
    try:
        row = conn.execute("select vec_version()").fetchone()
        assert row is not None
    finally:
        conn.close()


def test_chunk_vec_table_exists(test_db):
    conn = database.get_connection()
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE name='chunk_vec'"
        ).fetchall()
        assert rows, "chunk_vec 虚表应该在 init_db 建出来"
    finally:
        conn.close()


def _mk_doc(conn, doc_id=1, filename="doc.txt"):
    """确保 documents 里有一行（开启 foreign_keys 后，chunks.document_id 必须存在）。"""
    exists = conn.execute("SELECT id FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if not exists:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (?, ?, ?)",
                     (doc_id, filename, "body"))


def test_knn_returns_most_similar_first(test_db):
    """把三条向量写进 chunk + chunk_vec，KNN 应该按 cosine 距离排序。"""
    conn = database.get_connection()
    try:
        _mk_doc(conn)
        # 造 3 个 chunk
        for i, vec in enumerate([
            _mk_vec(1.0, 0.0, 0.0),   # 和 query 最近
            _mk_vec(0.0, 1.0, 0.0),   # 正交
            _mk_vec(0.0, 0.0, 1.0),   # 正交
        ]):
            cur = conn.execute(
                "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, ?, ?)",
                (i, f"chunk-{i}"),
            )
            cid = cur.lastrowid
            conn.execute(
                "INSERT INTO chunk_vec (chunk_id, embedding) VALUES (?, ?)",
                (cid, _serialize(vec)),
            )
        conn.commit()

        # 用 query = [1,0,0] 做 KNN
        results = retryeval._knn_search(conn, _mk_vec(1.0, 0.0, 0.0), 3)
        assert len(results) == 3
        # 第一条必须是 chunk-0（完全同向）
        assert results[0]["content"] == "chunk-0"
        assert results[0]["score"] > 0.9
    finally:
        conn.close()


def test_search_similar_chunks_uses_knn(test_db, monkeypatch):
    """search_similar_chunks 在 vec 可用时走 KNN（验证返回结构不变）。"""
    conn = database.get_connection()
    try:
        _mk_doc(conn)
        cur = conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 0, '内容A')"
        )
        conn.execute(
            "INSERT INTO chunk_vec (chunk_id, embedding) VALUES (?, ?)",
            (cur.lastrowid, _serialize(_mk_vec(1.0, 0.0, 0.0))),
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(retryeval, "get_embedding", lambda q: _mk_vec(1.0, 0.0, 0.0))

    results = retryeval.search_similar_chunks("测试", top_k=1)
    assert len(results) == 1
    assert results[0]["content"] == "内容A"
    assert set(results[0]) >= {"chunk_id", "document_id", "chunk_index", "content", "score"}


def test_chunk_service_writes_chunk_vec(test_db, monkeypatch):
    """save_document_chunks 写完 chunks 也要写 chunk_vec。"""
    monkeypatch.setattr(
        chunk_service,
        "get_embeddings",
        lambda texts: [_mk_vec(0.1, 0.2, 0.3) for _ in texts],
    )

    conn = database.get_connection()
    try:
        _mk_doc(conn)
        conn.commit()
    finally:
        conn.close()
    total = chunk_service.save_document_chunks(1, "这是一段测试文本。" * 20)

    conn = database.get_connection()
    try:
        n = conn.execute("SELECT COUNT(*) FROM chunk_vec").fetchone()[0]
        assert n == total
    finally:
        conn.close()
