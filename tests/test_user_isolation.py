"""多用户数据隔离（user_id）测试：documents / sessions / search 都只属于当前用户。"""

import sys

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _register_login(client, username):
    """注册+登录，返回 (headers, user_id)。需要先设 MKAI_AUTH=1。"""
    r = client.post("/auth/register", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    r = client.post("/auth/login", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    return {"Authorization": "Bearer " + token}, uid


def _insert_doc(user_id, filename, content="hello"):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, user_id) VALUES (?, ?, ?)",
            (filename, content, user_id),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def test_migration_adds_user_id(test_db):
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(documents)")]
        scols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)")]
    finally:
        conn.close()
    assert "user_id" in cols
    assert "user_id" in scols
    assert test_db.get_schema_version() >= 3


def test_documents_isolated_between_users(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, uid_a = _register_login(client, "alice")
    hb, uid_b = _register_login(client, "bobby")

    doc_a = _insert_doc(uid_a, "alice.txt")
    doc_b = _insert_doc(uid_b, "bobby.txt")

    # 列表只看到自己的
    da = client.get("/documents", headers=ha).json()
    assert da["total"] == 1
    assert da["documents"][0]["id"] == doc_a

    db_ = client.get("/documents", headers=hb).json()
    assert db_["total"] == 1
    assert db_["documents"][0]["id"] == doc_b

    # 别人的文档：读/删/切片 都 404
    assert client.get(f"/documents/{doc_b}", headers=ha).status_code == 404
    assert client.delete(f"/documents/{doc_b}", headers=ha).status_code == 404
    assert client.get(f"/documents/{doc_b}/chunks", headers=ha).status_code == 404

    # 自己的能看
    assert client.get(f"/documents/{doc_a}", headers=ha).status_code == 200


def test_stats_isolated(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, uid_a = _register_login(client, "alice")
    _insert_doc(uid_a, "a.txt")

    body = client.get("/stats", headers=ha).json()
    assert body["documents"] == 1

    # 另一个用户（还没文档）→ 0
    hb, uid_b = _register_login(client, "bobby")
    assert client.get("/stats", headers=hb).json()["documents"] == 0


def test_chunk_isolated(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, uid_a = _register_login(client, "alice")
    hb, uid_b = _register_login(client, "bobby")

    doc_b = _insert_doc(uid_b, "b.txt")
    conn = get_connection()
    try:
        cid = conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (?, ?, ?)",
            (doc_b, 0, "secret chunk"),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()

    assert client.get(f"/chunks/{cid}", headers=ha).status_code == 404
    assert client.get(f"/chunks/{cid}", headers=hb).status_code == 200


def test_search_passes_user_id(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, uid_a = _register_login(client, "alice")

    captured = {}

    def fake_hybrid_search(query, top_k=3, use_rerank=False, user_id=None, filters=None):
        captured["user_id"] = user_id
        return []

    monkeypatch.setattr(main, "hybrid_search", fake_hybrid_search)
    r = client.get("/search", params={"query": "x"}, headers=ha)
    assert r.status_code == 200
    assert captured["user_id"] == uid_a


def test_sessions_isolated(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, uid_a = _register_login(client, "alice")
    hb, uid_b = _register_login(client, "bobby")

    r = client.post("/sessions", json={"title": "mine"}, headers=ha)
    sid = r.json()["id"]

    assert any(s["id"] == sid for s in client.get("/sessions", headers=ha).json()["sessions"])
    assert client.get("/sessions", headers=hb).json()["sessions"] == []

    assert client.get(f"/sessions/{sid}/messages", headers=hb).status_code == 404
    assert client.delete(f"/sessions/{sid}", headers=hb).status_code == 404
    assert client.get(f"/sessions/{sid}/messages", headers=ha).status_code == 200


def test_default_user_zero_when_auth_off(client):
    # 没开鉴权 → uid=0；user_id=0 的旧数据照样能看
    doc = _insert_doc(0, "local.txt")
    assert client.get("/documents").json()["total"] == 1
    assert client.get(f"/documents/{doc}").status_code == 200

    # 只有别人的（user_id=5）→ 普通模式看不到
    _insert_doc(5, "other.txt")
    assert client.get("/documents").json()["total"] == 1


def test_keyword_search_user_filter(client, test_db, monkeypatch):
    """hybrid_search 的 keyword 路（不调 Ollama）也按 user 过滤。"""
    from backend import hybrid_search

    d1 = _insert_doc(1, "one.txt")
    d2 = _insert_doc(2, "two.txt")
    conn = get_connection()
    try:
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) VALUES (?, ?, ?)",
                     (d1, 0, "量子计算 alpha"))
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) VALUES (?, ?, ?)",
                     (d2, 0, "量子计算 beta"))
        conn.commit()
    finally:
        conn.close()

    res = hybrid_search.keyword_search("量子计算", top_k=5, user_id=1)
    assert len(res) == 1
    assert res[0]["document_id"] == d1

    res_all = hybrid_search.keyword_search("量子计算", top_k=5)
    assert len(res_all) == 2


def test_claim_local_data_script(test_db, monkeypatch):
    """scripts/claim_local_data.py：把 user_id=0 的旧数据归属给某用户。"""
    import importlib.util
    from pathlib import Path

    from backend import auth

    uid = auth.create_user("owner1", "password123")
    _insert_doc(0, "old.txt")

    path = Path(__file__).resolve().parent.parent / "scripts" / "claim_local_data.py"
    spec = importlib.util.spec_from_file_location("claim_local_data", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setattr(sys, "argv", ["claim_local_data.py", "owner1"])
    assert mod.main() == 0

    conn = get_connection()
    try:
        assert conn.execute("SELECT user_id FROM documents WHERE filename='old.txt'").fetchone()[0] == uid
    finally:
        conn.close()
