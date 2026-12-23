"""标签重命名 / 删除（POST /tags/rename、POST /tags/delete）的测试。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _add_doc(title, note, user_id=0):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, title, summary, user_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (title + ".md", "content " + title, title,
             json.dumps(note, ensure_ascii=False), user_id),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _summary(doc_id):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT summary FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        return json.loads(row["summary"]) if row and row["summary"] else {}
    finally:
        conn.close()


def test_rename_tag_updates_tags_and_keeps_note_fields(client):
    a = _add_doc("A", {"tldr": "摘要 A", "tags": ["RAG", "检索"], "domain": "AI"})
    b = _add_doc("B", {"tldr": "摘要 B", "tags": ["rag", "向量"]})
    c = _add_doc("C", {"tldr": "无关", "tags": ["生活"]})
    other = _add_doc("别人的", {"tldr": "别人的", "tags": ["RAG"]}, user_id=99)

    r = client.post("/tags/rename", json={"old": "rag", "new": "RAG 增强"})
    assert r.status_code == 200
    data = r.json()
    assert data == {
        "ok": True, "old": "rag", "new": "RAG 增强",
        "affected": 2, "limited": 0,
    }

    na = _summary(a)
    assert na["tags"] == ["RAG 增强", "检索"]
    assert na["tldr"] == "摘要 A" and na["domain"] == "AI"
    nb = _summary(b)
    assert nb["tags"] == ["RAG 增强", "向量"]
    assert nb["tldr"] == "摘要 B"
    # 不含旧标签的文档不动
    assert _summary(c)["tags"] == ["生活"]
    # 其他用户不被动
    assert _summary(other)["tags"] == ["RAG"]

    # GET /tags 统计同步更新
    tags = {t["tag"]: t["count"] for t in client.get("/tags").json()["tags"]}
    assert "RAG" not in tags and "rag" not in tags
    assert tags["RAG 增强"] == 2


def test_rename_tag_merges_duplicate_case_insensitive(client):
    doc = _add_doc("A", {"tldr": "x", "tags": ["RAG", "RAG2", "检索"]})
    r = client.post("/tags/rename", json={"old": "rag", "new": "RAG2"})
    assert r.status_code == 200
    assert r.json()["affected"] == 1
    assert _summary(doc)["tags"] == ["RAG2", "检索"]


def test_rename_tag_case_only(client):
    doc = _add_doc("A", {"tldr": "x", "tags": ["RAG", "检索"]})
    r = client.post("/tags/rename", json={"old": "RAG", "new": "rag"})
    assert r.status_code == 200
    assert r.json()["affected"] == 1
    assert _summary(doc)["tags"] == ["rag", "检索"]


def test_rename_tag_noop_and_missing(client):
    doc = _add_doc("A", {"tldr": "x", "tags": ["RAG"]})
    r = client.post("/tags/rename", json={"old": "RAG", "new": "RAG"})
    assert r.status_code == 200
    assert r.json()["affected"] == 0 and r.json()["limited"] == 0
    assert _summary(doc)["tags"] == ["RAG"]

    r = client.post("/tags/rename", json={"old": "不存在", "new": "新标签"})
    assert r.status_code == 200
    assert r.json()["affected"] == 0
    assert _summary(doc)["tags"] == ["RAG"]


def test_rename_tag_over_limit_skipped(client):
    tags = ["RAG"] + [f"t{i}" for i in range(20)]  # 共 21 个标签（历史超限数据）
    doc = _add_doc("A", {"tldr": "x", "tags": tags})
    r = client.post("/tags/rename", json={"old": "RAG", "new": "RAG2"})
    assert r.status_code == 200
    data = r.json()
    assert data["affected"] == 0 and data["limited"] == 1
    assert _summary(doc)["tags"] == tags


def test_delete_tag_case_insensitive_keeps_fields(client):
    a = _add_doc("A", {"tldr": "摘要 A", "tags": ["RAG", "检索"], "domain": "AI"})
    b = _add_doc("B", {"tldr": "摘要 B", "tags": ["rag"]})
    c = _add_doc("C", {"tldr": "无关", "tags": ["生活"]})
    other = _add_doc("别人的", {"tldr": "别人的", "tags": ["RAG"]}, user_id=99)

    r = client.post("/tags/delete", json={"tag": "RAG"})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "tag": "RAG", "affected": 2}

    na = _summary(a)
    assert na["tags"] == ["检索"]
    assert na["tldr"] == "摘要 A" and na["domain"] == "AI"
    assert _summary(b)["tags"] == []
    assert _summary(c)["tags"] == ["生活"]
    assert _summary(other)["tags"] == ["RAG"]

    # 再删一次不存在 → affected 0
    r = client.post("/tags/delete", json={"tag": "RAG"})
    assert r.status_code == 200
    assert r.json()["affected"] == 0

    tags = {t["tag"]: t["count"] for t in client.get("/tags").json()["tags"]}
    assert "RAG" not in tags and "rag" not in tags


def test_delete_tag_noop_missing(client):
    doc = _add_doc("A", {"tldr": "x", "tags": ["检索"]})
    r = client.post("/tags/delete", json={"tag": "不存在"})
    assert r.status_code == 200
    assert r.json()["affected"] == 0
    assert _summary(doc)["tags"] == ["检索"]


def test_tag_manage_validation(client):
    r = client.post("/tags/rename", json={"old": "  ", "new": "x"})
    assert r.status_code == 400
    r = client.post("/tags/rename", json={"old": "x", "new": "  "})
    assert r.status_code == 400
    r = client.post("/tags/rename", json={"old": "x", "new": "y" * 51})
    assert r.status_code == 400
    r = client.post("/tags/delete", json={"tag": "  "})
    assert r.status_code == 400


def test_tag_manage_whitespace_normalized(client):
    doc = _add_doc("A", {"tldr": "x", "tags": ["RAG", "检索"]})
    r = client.post("/tags/rename", json={"old": "  RAG  ", "new": "  RAG  增强 "})
    assert r.status_code == 200
    assert r.json()["old"] == "RAG" and r.json()["new"] == "RAG 增强"
    assert r.json()["affected"] == 1
    assert _summary(doc)["tags"] == ["RAG 增强", "检索"]
