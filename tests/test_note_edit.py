"""编辑笔记（PATCH /documents/{id}/note）的测试。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _insert_doc(summary=None, user_id=0):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, summary, user_id) VALUES (?, ?, ?, ?)",
            ("a.txt", "body", summary, user_id),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def test_edit_tags_only_keeps_other_fields(client):
    note = {"tldr": "旧 tldr", "problem": "p", "points": ["a"], "lecture": "讲课", "tags": ["旧"]}
    doc = _insert_doc(json.dumps(note, ensure_ascii=False))

    r = client.patch(f"/documents/{doc}/note", json={"tags": ["新1", "新2"]})
    assert r.status_code == 200
    assert r.json()["note"]["tags"] == ["新1", "新2"]
    assert r.json()["note"]["tldr"] == "旧 tldr"   # 没传的字段不动

    g = client.get(f"/documents/{doc}").json()
    assert g["note"]["tags"] == ["新1", "新2"]


def test_edit_all_fields(client):
    doc = _insert_doc(json.dumps({"tldr": "x"}, ensure_ascii=False))
    payload = {
        "tldr": "新的一句话",
        "problem": "新问题",
        "points": ["点1", "点2"],
        "lecture": "新讲解",
        "tags": ["tag1", "tag2"],
    }
    r = client.patch(f"/documents/{doc}/note", json=payload)
    assert r.status_code == 200
    for k, v in payload.items():
        assert r.json()["note"][k] == v


def test_edit_cleans_whitespace_and_empty(client):
    doc = _insert_doc(json.dumps({"tags": ["旧"]}, ensure_ascii=False))
    r = client.patch(f"/documents/{doc}/note",
                     json={"tags": ["  a  ", "", "  "], "points": ["  p1 ", ""]})
    assert r.json()["note"]["tags"] == ["a"]
    assert r.json()["note"]["points"] == ["p1"]


def test_edit_missing_doc_404(client):
    assert client.patch("/documents/99999/note", json={"tags": ["x"]}).status_code == 404


def test_edit_other_users_doc_404(client):
    # 没开鉴权 → uid=0；这条属于 uid=5 → 看不到
    doc = _insert_doc(json.dumps({"tags": []}, ensure_ascii=False), user_id=5)
    assert client.patch(f"/documents/{doc}/note", json={"tags": ["x"]}).status_code == 404


def test_too_many_tags_400(client):
    doc = _insert_doc(json.dumps({"tags": []}, ensure_ascii=False))
    tags = [f"t{i}" for i in range(21)]
    assert client.patch(f"/documents/{doc}/note", json={"tags": tags}).status_code == 400


def test_edit_on_doc_without_note(client):
    doc = _insert_doc(None)
    r = client.patch(f"/documents/{doc}/note", json={"tags": ["x"], "tldr": "t"})
    assert r.status_code == 200
    assert r.json()["note"]["tags"] == ["x"]
    assert r.json()["note"]["tldr"] == "t"
