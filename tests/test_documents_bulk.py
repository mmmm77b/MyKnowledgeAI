"""知识库文档批量操作 POST /documents/bulk 的测试（移动空间 / 批量删除 / 归属 / 参数校验）。"""

import pytest
from fastapi.testclient import TestClient

from backend.database import get_connection
from backend.main import MAX_BULK_DOCUMENTS, app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _add_doc(title, user_id=0, space_id=0):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, title, user_id, space_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (title + ".md", "content " + title, title, user_id, space_id),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _add_chunk(document_id, content="text"):
    from backend import fts_index
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (?, 0, ?)",
            (document_id, content),
        )
        chunk_id = cur.lastrowid
        fts_index.index_chunk(conn, chunk_id, content)
        conn.commit()
        return chunk_id
    finally:
        conn.close()


def _add_space(name, user_id=0):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO spaces (name, user_id) VALUES (?, ?)", (name, user_id)
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _add_item(document_id):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, "
            "published_at, document_id) VALUES ('hn', 'e1', 't', 'https://x', 'h', "
            "'2026-01-01', ?)",
            (document_id,),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def test_bulk_move_space(client):
    sid = _add_space("RAG 专题")
    a = _add_doc("A")
    b = _add_doc("B")
    other = _add_doc("别人的", user_id=99)
    r = client.post("/documents/bulk", json={
        "ids": [a, b, a, 99999, other],
        "action": "move_space",
        "space_id": sid,
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["action"] == "move_space"
    assert data["requested"] == 4          # 去重 + 未知 id 也计入 requested
    assert data["affected"] == 2
    assert data["skipped"] == 2
    assert data["space_id"] == sid
    conn = get_connection()
    try:
        rows = {r["id"]: r["space_id"] for r in conn.execute(
            "SELECT id, space_id FROM documents").fetchall()}
    finally:
        conn.close()
    assert rows[a] == sid and rows[b] == sid
    assert rows[other] == 0

    # 移回未分组
    r2 = client.post("/documents/bulk", json={
        "ids": [a], "action": "move_space", "space_id": 0,
    })
    assert r2.status_code == 200
    assert r2.json()["affected"] == 1 and r2.json()["space_id"] == 0
    conn = get_connection()
    try:
        assert conn.execute("SELECT space_id FROM documents WHERE id = ?", (a,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_bulk_move_space_requires_own_space(client):
    other_space = _add_space("别人的空间", user_id=99)
    mine = _add_space("我的空间")
    doc = _add_doc("A")
    # 目标空间不存在 / 不属于当前用户 → 400
    r = client.post("/documents/bulk", json={
        "ids": [doc], "action": "move_space", "space_id": 99999,
    })
    assert r.status_code == 400
    r = client.post("/documents/bulk", json={
        "ids": [doc], "action": "move_space", "space_id": other_space,
    })
    assert r.status_code == 400
    r = client.post("/documents/bulk", json={
        "ids": [doc], "action": "move_space", "space_id": -1,
    })
    assert r.status_code == 400
    # 缺 space_id → 400
    r = client.post("/documents/bulk", json={"ids": [doc], "action": "move_space"})
    assert r.status_code == 400
    # 合法空间
    r = client.post("/documents/bulk", json={
        "ids": [doc], "action": "move_space", "space_id": mine,
    })
    assert r.status_code == 200 and r.json()["affected"] == 1


def test_bulk_delete_cascades_and_isolates_users(client):
    a = _add_doc("A")
    b = _add_doc("B")
    other = _add_doc("别人的", user_id=99)
    chunk_a = _add_chunk(a, "alpha")
    _add_chunk(b, "beta")
    _add_chunk(other, "other")
    item_a = _add_item(a)
    r = client.post("/documents/bulk", json={
        "ids": [a, b, a, 99999, other], "action": "delete",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["action"] == "delete"
    assert data["requested"] == 4
    assert data["affected"] == 2
    assert data["skipped"] == 2
    conn = get_connection()
    try:
        left = {r["id"] for r in conn.execute("SELECT id FROM documents").fetchall()}
        chunks = conn.execute("SELECT id FROM chunks WHERE document_id IN (?, ?)",
                              (a, b)).fetchall()
        fts = conn.execute("SELECT chunk_id FROM chunks_fts WHERE chunk_id = ?",
                           (chunk_a,)).fetchall()
        item = conn.execute("SELECT document_id FROM items WHERE id = ?",
                            (item_a,)).fetchone()
        other_chunks = conn.execute("SELECT COUNT(*) c FROM chunks WHERE document_id = ?",
                                    (other,)).fetchone()["c"]
        other_exists = conn.execute("SELECT COUNT(*) c FROM documents WHERE id = ?",
                                    (other,)).fetchone()["c"]
    finally:
        conn.close()
    assert a not in left and b not in left and other in left
    assert chunks == []
    assert fts == []
    assert item["document_id"] is None
    assert other_chunks == 1 and other_exists == 1


def test_bulk_validation(client):
    doc = _add_doc("A")
    assert client.post("/documents/bulk", json={"ids": [], "action": "delete"}).status_code == 400
    assert client.post("/documents/bulk", json={"ids": [doc], "action": "x"}).status_code == 400
    assert client.post("/documents/bulk", json={"ids": [0, -1], "action": "delete"}).status_code == 400
    too_many = list(range(1, MAX_BULK_DOCUMENTS + 2))
    r = client.post("/documents/bulk", json={"ids": too_many, "action": "delete"})
    assert r.status_code == 400
    assert "最多批量操作" in r.json()["detail"]
