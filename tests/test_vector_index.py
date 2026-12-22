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
                "INSERT INTO chunk_vec (chunk_id, embedding, user_id) VALUES (?, ?, 0)",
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
            "INSERT INTO chunk_vec (chunk_id, embedding, user_id) VALUES (?, ?, 0)",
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


def test_chunk_vec_has_user_id_column(test_db):
    conn = database.get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(chunk_vec)")]
    finally:
        conn.close()
    assert "user_id" in cols


def test_migration_026_rebuilds_chunk_vec_with_user(test_db):
    """旧 chunk_vec（无 user_id 列）→ 重建并回填 user_id。"""
    import json
    conn = database.get_connection()
    try:
        conn.execute("DROP TABLE chunk_vec")
        conn.execute(
            f"CREATE VIRTUAL TABLE chunk_vec USING vec0("
            f"chunk_id integer primary key, "
            f"embedding float[{database.VECTOR_DIMENSION}] distance_metric=cosine)"
        )
        conn.execute("INSERT INTO documents (id, filename, content, user_id) "
                     "VALUES (5, 'd5.txt', 'b', 5)")
        conn.execute("INSERT INTO chunks (id, document_id, chunk_index, content, embedding) "
                     "VALUES (50, 5, 0, 'c', ?)", (json.dumps(_mk_vec(1.0, 0.0, 0.0)),))
        conn.execute("INSERT INTO chunk_vec (chunk_id, embedding) VALUES (50, ?)",
                     (_serialize(_mk_vec(1.0, 0.0, 0.0)),))
        conn.commit()
        database._migration_026_chunk_vec_user(conn)
        conn.commit()
        row = conn.execute(
            "SELECT user_id FROM chunk_vec WHERE chunk_id = 50").fetchone()
        assert row is not None and row[0] == 5
    finally:
        conn.close()


def test_knn_search_user_filter_no_leak(test_db):
    """多用户 KNN：其他用户 chunk 很多时，过滤后仍能找到当前用户的命中（不再漏检）。"""
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content, user_id) "
                     "VALUES (1, 'u1.txt', 'body', 1)")
        conn.execute("INSERT INTO documents (id, filename, content, user_id) "
                     "VALUES (2, 'u2.txt', 'body', 2)")
        # user 2 有 60 条几乎同向的 chunk，会把全局 top-50 占满
        for i in range(60):
            cur = conn.execute(
                "INSERT INTO chunks (document_id, chunk_index, content) VALUES (2, ?, ?)",
                (i, f"u2-chunk-{i}"),
            )
            conn.execute(
                "INSERT INTO chunk_vec (chunk_id, embedding, user_id) VALUES (?, ?, 2)",
                (cur.lastrowid, _serialize(_mk_vec(1.0, 0.0, 0.0))),
            )
        cur = conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 0, 'u1-chunk')")
        u1_chunk_id = cur.lastrowid
        conn.execute(
            "INSERT INTO chunk_vec (chunk_id, embedding, user_id) VALUES (?, ?, 1)",
            (u1_chunk_id, _serialize(_mk_vec(0.9, 0.1, 0.0))),
        )
        conn.commit()

        got = retryeval._knn_search(conn, _mk_vec(1.0, 0.0, 0.0), top_k=1, user_id=1)
        assert len(got) == 1
        assert got[0]["content"] == "u1-chunk"

        # 不按用户过滤时，全局 top-1 是 user 2 的 chunk
        any_user = retryeval._knn_search(conn, _mk_vec(1.0, 0.0, 0.0), top_k=1)
        assert any_user[0]["document_id"] == 2
    finally:
        conn.close()


def test_chunk_service_sets_chunk_vec_user_id(test_db, monkeypatch):
    """save_document_chunks 写 chunk_vec 时带上文档的 user_id。"""
    monkeypatch.setattr(chunk_service, "get_embeddings",
                        lambda texts: [_mk_vec(0.1, 0.2, 0.3) for _ in texts])
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content, user_id) "
                     "VALUES (1, 'u7.txt', 'body', 7)")
        conn.commit()
    finally:
        conn.close()
    chunk_service.save_document_chunks(1, "这是一段测试文本。" * 20)
    conn = database.get_connection()
    try:
        uids = [r[0] for r in conn.execute("SELECT user_id FROM chunk_vec").fetchall()]
    finally:
        conn.close()
    assert uids and all(u == 7 for u in uids)


def test_scan_search_size_guard(test_db, monkeypatch):
    """全表扫描回退：chunk 数超过 MKAI_SCAN_MAX_CHUNKS 时返回 []（规模保护）。"""
    import json
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'b')")
        for i in range(2):
            conn.execute(
                "INSERT INTO chunks (document_id, chunk_index, content, embedding) "
                "VALUES (1, ?, ?, ?)",
                (i, f"c{i}", json.dumps(_mk_vec(1.0, 0.0, 0.0))),
            )
        conn.commit()
        q = _mk_vec(1.0, 0.0, 0.0)
        monkeypatch.setenv("MKAI_SCAN_MAX_CHUNKS", "1")   # 2 > 1 → 返回 []
        assert retryeval._scan_search(conn, q, 3) == []
        monkeypatch.setenv("MKAI_SCAN_MAX_CHUNKS", "0")   # 0 = 不限制
        assert len(retryeval._scan_search(conn, q, 3)) == 2
    finally:
        conn.close()
