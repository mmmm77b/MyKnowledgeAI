"""跨文档知识关联（/documents/{id}/related）的测试。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend import database, related
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _add_doc(title, vectors, user_id=0):
    conn = database.get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, user_id, title) VALUES (?, ?, ?, ?)",
            (title, "正文内容", user_id, title),
        )
        doc_id = cur.lastrowid
        for index, vector in enumerate(vectors):
            conn.execute(
                "INSERT INTO chunks (document_id, chunk_index, content, embedding) "
                "VALUES (?, ?, ?, ?)",
                (doc_id, index, "片段内容", json.dumps(vector)),
            )
        conn.commit()
        return doc_id
    finally:
        conn.close()


def test_related_orders_by_similarity_and_excludes_self(test_db):
    a = _add_doc("A", [[1, 0, 0]])
    b = _add_doc("B", [[0.9, 0.1, 0]])
    c = _add_doc("C", [[0.2, 0.8, 0]])
    d = _add_doc("D", [[0.1, 0.1, 1]])
    # 多片段文档：取平均向量 [0.5, 0.5, 0] → 与 A 相似度约 0.707
    e = _add_doc("E", [[1, 0, 0], [0, 1, 0]])

    items = related.related_documents(a, user_id=0, top_k=5)
    ids = [item["document_id"] for item in items]
    assert a not in ids
    assert ids[:2] == [b, e]
    assert items[0]["title"] == "B"
    assert ids.index(c) < ids.index(d)
    assert items[1]["score"] == pytest.approx(0.7071, abs=0.001)
    # top_k 截断
    assert [i["document_id"] for i in related.related_documents(a, 0, top_k=1)] == [b]


def test_related_is_isolated_by_user(test_db):
    mine = _add_doc("我的", [[1, 0, 0]], user_id=0)
    other = _add_doc("别人的", [[1, 0, 0]], user_id=1)

    items = related.related_documents(mine, user_id=0)
    assert items == []                      # 看不到别人的文档
    assert related.related_documents(other, user_id=0) is None
    assert related.related_documents(other, user_id=1) == []


def test_related_handles_docs_without_vectors(test_db):
    empty = _add_doc("没向量", [])
    assert related.related_documents(empty, user_id=0) == []


def test_related_endpoint(client):
    a = _add_doc("A", [[1, 0, 0]])
    b = _add_doc("B", [[1, 0.1, 0]])
    c = _add_doc("C", [[0.1, 1, 0]])

    r = client.get(f"/documents/{a}/related?top_k=1")
    assert r.status_code == 200
    body = r.json()
    assert body["document_id"] == a
    assert [item["document_id"] for item in body["related"]] == [b]

    r2 = client.get(f"/documents/{a}/related")
    assert [i["document_id"] for i in r2.json()["related"]] == [b, c]

    assert client.get(f"/documents/{a}/related?top_k=99").status_code == 400
    assert client.get("/documents/999999/related").status_code == 404
