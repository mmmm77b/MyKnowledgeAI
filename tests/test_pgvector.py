"""pgvector（Postgres 向量索引）相关测试 —— 不连真 Postgres，用 fake conn。"""

from backend import retryeval


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class FakeConn:
    """记录 SQL/参数，返回预置行。"""

    def __init__(self, rows):
        self.rows = rows
        self.sql = None
        self.params = None

    def execute(self, sql, params=None):
        self.sql = sql
        self.params = params
        return FakeCursor(self.rows)


def test_pgvector_search_builds_distance_query():
    rows = [
        {"chunk_id": 1, "document_id": 10, "chunk_index": 0, "content": "a", "distance": 0.0},
        {"chunk_id": 2, "document_id": 10, "chunk_index": 1, "content": "b", "distance": 0.5},
    ]
    conn = FakeConn(rows)
    res = retryeval._pgvector_search(conn, [1.0, 0.0], 2, user_id=None)

    assert "<=" in conn.sql or "<=>" in conn.sql
    assert "embedding_vec" in conn.sql
    # 参数顺序：vec_literal（distance）… vec_literal … top_k
    assert conn.params[-1] == 2
    assert len(res) == 2
    assert res[0]["score"] == 1.0
    assert res[1]["score"] == 0.5


def test_pgvector_search_user_filter_adds_param():
    conn = FakeConn([])
    retryeval._pgvector_search(conn, [1.0], 3, user_id=7)
    assert "user_id" in conn.sql
    assert 7 in conn.params


def test_pgvector_search_swallows_errors():
    class Boom:
        def execute(self, *a, **k):
            raise RuntimeError("no pgvector")

    assert retryeval._pgvector_search(Boom(), [1.0], 3) == []


def test_search_similar_chunks_uses_pgvector_when_sqlite_vec_absent(monkeypatch):
    """模拟 PG 模式：vec_available False + pgvector_available True → 走 _pgvector_search。"""
    from backend import database

    monkeypatch.setattr(retryeval, "get_embedding", lambda q: [1.0, 0.0])
    monkeypatch.setattr(retryeval, "vec_available", lambda: False)
    monkeypatch.setattr(database, "pgvector_available", lambda: True)

    called = {}

    def fake_pg(conn, qv, k, user_id=None):
        called["ok"] = True
        return [{"chunk_id": 1, "document_id": 1, "chunk_index": 0,
                 "content": "x", "score": 0.9}]

    monkeypatch.setattr(retryeval, "_pgvector_search", fake_pg)

    class C:
        def close(self): pass

    monkeypatch.setattr(retryeval, "get_connection", lambda: C())
    out = retryeval.search_similar_chunks("hi", 3)
    assert called.get("ok") is True
    assert out and out[0]["content"] == "x"


def test_vector_backends_order():
    from backend import retryeval
    names = [b[0] for b in retryeval._vector_backends()]
    assert names == ["sqlite-vec", "pgvector", "scan"]


def test_search_similar_chunks_backend_name_forces_one(monkeypatch):
    from backend import retryeval
    monkeypatch.setattr(retryeval, "get_embedding", lambda q: [1.0, 0.0])
    monkeypatch.setattr(retryeval, "vec_available", lambda: False)

    class C:
        def close(self): pass
    monkeypatch.setattr(retryeval, "get_connection", lambda: C())

    called = {}
    def fake_scan(conn, qv, k, user_id=None):
        called["scan"] = True
        return [{"chunk_id": 1, "document_id": 1, "chunk_index": 0,
                 "content": "s", "score": 0.1}]
    monkeypatch.setattr(retryeval, "_scan_search", fake_scan)

    out = retryeval.search_similar_chunks("hi", 3, backend_name="scan")
    assert called.get("scan") is True and len(out) == 1
