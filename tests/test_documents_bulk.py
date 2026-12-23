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


def _set_summary(doc_id, summary):
    import json
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE documents SET summary = ? WHERE id = ?",
            (json.dumps(summary, ensure_ascii=False) if isinstance(summary, dict) else summary,
             doc_id),
        )
        conn.commit()
    finally:
        conn.close()


def _get_tags(doc_id):
    import json
    conn = get_connection()
    try:
        row = conn.execute("SELECT summary FROM documents WHERE id = ?", (doc_id,)).fetchone()
    finally:
        conn.close()
    if not row or not row["summary"]:
        return []
    note = json.loads(row["summary"])
    return note.get("tags") or []


def test_bulk_add_and_remove_tags(client):
    a = _add_doc("A")
    b = _add_doc("B")
    other = _add_doc("别人的", user_id=99)
    _set_summary(a, {"tldr": "旧摘要", "tags": ["RAG"]})
    _set_summary(other, {"tags": ["保留"]})

    r = client.post("/documents/bulk", json={
        "ids": [a, b, a, 99999, other],
        "action": "add_tags",
        "tags": ["  AI ", "RAG", "AI", "", "AI  工程"],
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["action"] == "add_tags"
    assert data["requested"] == 4
    assert data["affected"] == 2
    assert data["skipped"] == 2
    assert data["limited"] == 0
    assert data["tags"] == ["AI", "RAG", "AI 工程"]
    assert _get_tags(a) == ["RAG", "AI", "AI 工程"]
    assert _get_tags(b) == ["AI", "RAG", "AI 工程"]
    assert _get_tags(other) == ["保留"]
    import json
    conn = get_connection()
    try:
        note_a = json.loads(conn.execute(
            "SELECT summary FROM documents WHERE id = ?", (a,)).fetchone()["summary"])
    finally:
        conn.close()
    assert note_a["tldr"] == "旧摘要"  # 其它笔记字段保留

    # 移除标签（含不存在的标签）；未持有该标签的文档不算 affected
    r2 = client.post("/documents/bulk", json={
        "ids": [a, b], "action": "remove_tags", "tags": ["RAG", "不存在"],
    })
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["action"] == "remove_tags"
    assert d2["affected"] == 2 and d2["skipped"] == 0 and d2["limited"] == 0
    assert _get_tags(a) == ["AI", "AI 工程"]
    assert _get_tags(b) == ["AI", "AI 工程"]

    # 再次移除同样的标签：没变化 → affected 0
    r3 = client.post("/documents/bulk", json={
        "ids": [a, b], "action": "remove_tags", "tags": ["RAG"],
    })
    assert r3.status_code == 200
    assert r3.json()["affected"] == 0 and r3.json()["skipped"] == 2
    assert _get_tags(a) == ["AI", "AI 工程"]

    # 损坏的 summary（非 JSON）按空笔记处理
    broken = _add_doc("坏摘要")
    _set_summary(broken, "not-json")
    r4 = client.post("/documents/bulk", json={
        "ids": [broken], "action": "add_tags", "tags": ["修复"],
    })
    assert r4.status_code == 200 and r4.json()["affected"] == 1
    assert _get_tags(broken) == ["修复"]


def test_bulk_tags_validation_and_limit(client):
    doc = _add_doc("A")
    assert client.post("/documents/bulk", json={
        "ids": [doc], "action": "add_tags", "tags": []}).status_code == 400
    assert client.post("/documents/bulk", json={
        "ids": [doc], "action": "add_tags", "tags": [" ", ""]}).status_code == 400
    assert client.post("/documents/bulk", json={
        "ids": [doc], "action": "remove_tags"}).status_code == 400
    many = [f"t{i}" for i in range(21)]
    r = client.post("/documents/bulk", json={
        "ids": [doc], "action": "add_tags", "tags": many})
    assert r.status_code == 400 and "最多" in r.json()["detail"]
    long_tag = "字" * 51
    r = client.post("/documents/bulk", json={
        "ids": [doc], "action": "add_tags", "tags": [long_tag]})
    assert r.status_code == 400 and "单个标签" in r.json()["detail"]

    # 单文档已有 20 个标签：再加 1 个被跳过并计入 limited
    full = _add_doc("满标签")
    _set_summary(full, {"tags": [f"tag{i}" for i in range(20)]})
    r = client.post("/documents/bulk", json={
        "ids": [full], "action": "add_tags", "tags": ["new"]})
    assert r.status_code == 200
    data = r.json()
    assert data["affected"] == 0 and data["limited"] == 1 and data["skipped"] == 1
    assert len(_get_tags(full)) == 20
    # 19 个标签再加 1 个可以到 20
    almost = _add_doc("差一个")
    _set_summary(almost, {"tags": [f"tag{i}" for i in range(19)]})
    r = client.post("/documents/bulk", json={
        "ids": [almost], "action": "add_tags", "tags": ["tag19"]})
    assert r.status_code == 200
    assert r.json()["affected"] == 1 and r.json()["limited"] == 0
    assert len(_get_tags(almost)) == 20
