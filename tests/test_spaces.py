"""知识空间（多知识库）测试：CRUD、文档归属、列表/检索/问答过滤、用户隔离。"""

import pytest
from fastapi.testclient import TestClient

from backend import hybrid_search
from backend.database import get_connection
from backend.main import app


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
            (title + ".md", "content", title, user_id, space_id),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _register_login(client, username):
    r = client.post("/auth/register", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    r = client.post("/auth/login", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}, uid


def test_migration_adds_spaces_and_space_id(test_db):
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(documents)")]
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()]
    finally:
        conn.close()
    assert "space_id" in cols
    assert "spaces" in tables
    assert test_db.get_schema_version() >= 24


def test_migration_v28_adds_space_sort_and_archived_columns(test_db):
    assert test_db.get_schema_version() >= 28
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(spaces)")]
    finally:
        conn.close()
    assert "sort_order" in cols
    assert "archived" in cols


def test_space_sort_order_reorder_and_validation(client):
    s1 = client.post("/spaces", json={"name": "A"}).json()
    s2 = client.post("/spaces", json={"name": "B"}).json()
    s3 = client.post("/spaces", json={"name": "C"}).json()
    assert [s1["sort_order"], s2["sort_order"], s3["sort_order"]] == [0, 1, 2]
    assert all(s["archived"] is False for s in (s1, s2, s3))

    # 把 C 排到最前，A/B 依次后移
    r = client.patch(f"/spaces/{s3['id']}", json={"sort_order": 0})
    assert r.status_code == 200
    assert r.json()["sort_order"] == 0
    assert client.patch(f"/spaces/{s1['id']}", json={"sort_order": 1}).status_code == 200
    assert client.patch(f"/spaces/{s2['id']}", json={"sort_order": 2}).status_code == 200
    names = [s["name"] for s in client.get("/spaces").json()["spaces"]]
    assert names == ["C", "A", "B"]

    # 相同 sort_order 按 id 兜底：B(2) → A(5,id1) → C(5,id3)
    client.patch(f"/spaces/{s3['id']}", json={"sort_order": 5})
    client.patch(f"/spaces/{s1['id']}", json={"sort_order": 5})
    names = [s["name"] for s in client.get("/spaces").json()["spaces"]]
    assert names == ["B", "A", "C"]

    assert client.patch(f"/spaces/{s3['id']}", json={"sort_order": -1}).status_code == 400
    assert client.patch(f"/spaces/{s3['id']}", json={"sort_order": 1000001}).status_code == 400


def test_space_archive_hides_in_list_but_keeps_full_search(client):
    sid = client.post("/spaces", json={"name": "归档空间"}).json()["id"]
    doc = _add_doc("X")
    client.patch(f"/documents/{doc}/space", json={"space_id": sid})

    r = client.patch(f"/spaces/{sid}", json={"archived": True})
    assert r.status_code == 200
    assert r.json()["archived"] is True

    listing = client.get("/spaces").json()
    assert listing["total"] == 0
    assert listing["spaces"] == []
    with_archived = client.get("/spaces", params={"include_archived": 1}).json()
    assert with_archived["total"] == 1
    assert with_archived["spaces"][0]["id"] == sid
    assert with_archived["spaces"][0]["archived"] is True

    # 归档只影响空间管理列表；不传 space_id 的列表/导出/按空间过滤仍包含其中文档
    all_docs = client.get("/documents").json()
    assert all_docs["total"] == 1
    assert all_docs["documents"][0]["id"] == doc
    assert client.get("/export").json()["documents"][0]["id"] == doc
    assert client.get("/documents", params={"space_id": sid}).json()["total"] == 1

    # 恢复归档
    assert client.patch(f"/spaces/{sid}", json={"archived": False}).status_code == 200
    assert client.get("/spaces").json()["total"] == 1


def test_space_archive_validation_and_user_isolation(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, _ = _register_login(client, "alice")
    hb, _ = _register_login(client, "bobby")

    sid = client.post("/spaces", json={"name": "Alice 空间"}, headers=ha).json()["id"]
    sb = client.post("/spaces", json={"name": "Bob 空间"}, headers=hb).json()
    # 排序号按用户各自从 0 开始
    assert sb["sort_order"] == 0

    # 非法 archived 值由 Pydantic 校验拒绝
    assert client.patch(f"/spaces/{sid}", json={"archived": "maybe"}, headers=ha).status_code == 422
    # 不能归档/排序别人的空间
    assert client.patch(f"/spaces/{sid}", json={"archived": True}, headers=hb).status_code == 404
    assert client.patch(f"/spaces/{sid}", json={"sort_order": 9}, headers=hb).status_code == 404

    assert client.patch(f"/spaces/{sid}", json={"archived": True}, headers=ha).status_code == 200
    assert client.get("/spaces", headers=ha).json()["total"] == 0
    assert client.get("/spaces", params={"include_archived": 1}, headers=ha).json()["total"] == 1
    assert client.get("/spaces", params={"include_archived": 1}, headers=hb).json()["total"] == 1


def test_spaces_crud_and_validation(client):
    assert client.get("/spaces").json() == {"total": 0, "ungrouped": 0, "spaces": []}

    created = client.post("/spaces", json={"name": " RAG 专题 ", "description": "检索增强生成"})
    assert created.status_code == 200
    space = created.json()
    assert space["name"] == "RAG 专题"
    assert space["description"] == "检索增强生成"
    assert space["document_count"] == 0
    sid = space["id"]

    assert client.post("/spaces", json={"name": "RAG 专题"}).status_code == 400
    assert client.post("/spaces", json={"name": "   "}).status_code == 400
    assert client.post("/spaces", json={"name": "x" * 41}).status_code == 400
    assert client.post("/spaces", json={"name": "ok", "description": "d" * 201}).status_code == 400

    listing = client.get("/spaces").json()
    assert listing["total"] == 1
    assert listing["spaces"][0]["id"] == sid
    assert listing["ungrouped"] == 0

    patched = client.patch(f"/spaces/{sid}", json={"name": "RAG 进阶"})
    assert patched.status_code == 200
    assert patched.json()["name"] == "RAG 进阶"
    assert patched.json()["description"] == "检索增强生成"

    other = client.post("/spaces", json={"name": "Agent 专题"}).json()
    assert client.patch(f"/spaces/{other['id']}", json={"name": "RAG 进阶"}).status_code == 400
    assert client.patch("/spaces/99999", json={"name": "x"}).status_code == 404

    deleted = client.delete(f"/spaces/{sid}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "space_id": sid}
    assert client.delete(f"/spaces/{sid}").status_code == 404
    assert client.get("/spaces").json()["total"] == 1


def test_document_space_assign_and_list_filter(client):
    a = _add_doc("A")
    b = _add_doc("B")
    c = _add_doc("C")
    sid = client.post("/spaces", json={"name": "RAG 专题"}).json()["id"]

    r = client.patch(f"/documents/{a}/space", json={"space_id": sid})
    assert r.status_code == 200
    assert r.json() == {"document_id": a, "space_id": sid}
    assert client.patch(f"/documents/{b}/space", json={"space_id": sid}).status_code == 200

    assert client.patch("/documents/99999/space", json={"space_id": sid}).status_code == 404
    assert client.patch(f"/documents/{c}/space", json={"space_id": 99999}).status_code == 400
    assert client.patch(f"/documents/{c}/space", json={"space_id": -1}).status_code == 400

    all_docs = client.get("/documents").json()
    assert all_docs["total"] == 3
    assert {d["id"] for d in all_docs["documents"]} == {a, b, c}
    assert next(d for d in all_docs["documents"] if d["id"] == a)["space_id"] == sid

    in_space = client.get("/documents", params={"space_id": sid}).json()
    assert in_space["total"] == 2
    assert {d["id"] for d in in_space["documents"]} == {a, b}

    ungrouped = client.get("/documents", params={"space_id": 0}).json()
    assert ungrouped["total"] == 1
    assert ungrouped["documents"][0]["id"] == c

    assert client.get("/documents", params={"space_id": -1}).status_code == 400
    spaces_list = client.get("/spaces").json()
    assert spaces_list["spaces"][0]["document_count"] == 2
    assert spaces_list["ungrouped"] == 1

    # 移回未分组
    back = client.patch(f"/documents/{a}/space", json={"space_id": 0})
    assert back.status_code == 200
    assert client.get("/documents", params={"space_id": 0}).json()["total"] == 2


def test_delete_space_moves_documents_to_ungrouped(client):
    doc = _add_doc("A")
    sid = client.post("/spaces", json={"name": "临时空间"}).json()["id"]
    client.patch(f"/documents/{doc}/space", json={"space_id": sid})

    assert client.delete(f"/spaces/{sid}").status_code == 200
    docs = client.get("/documents").json()["documents"]
    assert len(docs) == 1
    assert docs[0]["id"] == doc
    assert docs[0]["space_id"] == 0
    assert client.get("/spaces").json()["ungrouped"] == 1


def test_spaces_user_isolation(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    ha, uid_a = _register_login(client, "alice")
    hb, uid_b = _register_login(client, "bobby")

    sa = client.post("/spaces", json={"name": "Alice 空间"}, headers=ha).json()
    doc_a = _add_doc("A", user_id=uid_a)

    # 另一个用户看不到、改不了、删不掉、也不能把文档放进别人的空间
    assert client.get("/spaces", headers=hb).json()["total"] == 0
    assert client.patch(f"/spaces/{sa['id']}", json={"name": "x"}, headers=hb).status_code == 404
    assert client.delete(f"/spaces/{sa['id']}", headers=hb).status_code == 404
    assert client.patch(f"/documents/{doc_a}/space", json={"space_id": sa["id"]},
                        headers=hb).status_code == 404

    # 自己的文档不能放进别人的空间
    doc_b = _add_doc("B", user_id=uid_b)
    assert client.patch(f"/documents/{doc_b}/space", json={"space_id": sa["id"]},
                        headers=hb).status_code == 400
    assert client.patch(f"/documents/{doc_b}/space", json={"space_id": 0},
                        headers=hb).status_code == 200
    assert client.patch(f"/documents/{doc_a}/space", json={"space_id": sa["id"]},
                        headers=ha).status_code == 200
    assert client.get("/documents", params={"space_id": sa["id"]},
                      headers=ha).json()["total"] == 1
    assert client.get("/documents", params={"space_id": sa["id"]},
                      headers=hb).json()["total"] == 0


def test_allowed_by_space(test_db):
    a = _add_doc("A", space_id=0)
    b = _add_doc("B", space_id=7)
    c = _add_doc("C", space_id=7)
    assert hybrid_search._allowed_document_ids(filters={"space_id": 7}) == {b, c}
    assert hybrid_search._allowed_document_ids(filters={"space_id": "7"}) == {b, c}
    assert hybrid_search._allowed_document_ids(filters={"space_id": "0"}) == {a}
    assert hybrid_search._allowed_document_ids(filters={"space_id": ""}) is None
    assert hybrid_search._allowed_document_ids(filters={"space_id": "bad"}) is None


def test_search_endpoint_forwards_space_filter(client, monkeypatch):
    from backend import main

    captured = {}

    def fake(query, top_k=3, use_rerank=False, user_id=None, filters=None):
        captured["filters"] = filters
        return []

    monkeypatch.setattr(main, "hybrid_search", fake)
    r = client.get("/search", params={"query": "x", "space_id": 3, "tag": "rag"})
    assert r.status_code == 200
    assert captured["filters"] == {"tag": "rag", "space_id": "3"}
    assert client.get("/search", params={"query": "x", "space_id": -1}).status_code == 400

    r0 = client.get("/search", params={"query": "x", "space_id": 0})
    assert r0.status_code == 200
    assert captured["filters"] == {"space_id": "0"}


def test_chat_routes_forward_space_filter(client, monkeypatch):
    from backend import main

    captured = {}

    def fake_answer(question, top_k=3, think=False, history=None, user_id=None, filters=None):
        captured["chat"] = filters
        return {"question": question, "answer": "ok", "sources": [], "citations": []}

    def fake_stream(**kwargs):
        captured["stream"] = kwargs["filters"]
        yield {"type": "sources", "sources": []}
        yield {"type": "token", "text": "ok"}
        yield {"type": "done"}

    monkeypatch.setattr(main, "answer_question", fake_answer)
    monkeypatch.setattr(main, "answer_question_stream", fake_stream)

    chat = client.post("/chat", json={"question": "q", "space_id": 5})
    stream = client.post("/chat/stream", json={"question": "q", "space_id": 0})
    assert chat.status_code == 200
    assert stream.status_code == 200
    assert captured["chat"] == {"space_id": "5"}
    assert captured["stream"] == {"space_id": "0"}

    both = client.post("/chat", json={"question": "q", "space_id": 5,
                                      "published_within_hours": 24})
    assert both.status_code == 200
    assert captured["chat"]["space_id"] == "5"
    assert captured["chat"]["published_from"]

    assert client.post("/chat", json={"question": "q", "space_id": -1}).status_code == 400

    # 不传 space_id（问答页选「全部知识」）→ 不设过滤，保持全库检索兼容
    plain = client.post("/chat", json={"question": "q"})
    assert plain.status_code == 200
    assert captured["chat"] is None
    plain_stream = client.post("/chat/stream", json={"question": "q"})
    assert plain_stream.status_code == 200
    assert captured["stream"] is None


def test_agent_search_kb_forwards_space(monkeypatch):
    """Agent 的 search_kb 在 _CURRENT_SPACE 有值时按空间过滤。"""
    from backend import agent

    captured = {}

    def fake(query, top_k=3, user_id=None, use_rerank=False, filters=None):
        captured["filters"] = filters
        return [{"content": "片段", "score": 0.9}]

    monkeypatch.setattr(agent, "hybrid_search", fake)
    # 直接设置 _CURRENT_SPACE 来验证 _tool_search_kb 的过滤逻辑
    token = agent._CURRENT_SPACE.set(7)
    try:
        agent._tool_search_kb("知识库里讲了 RAG 吗")
        assert captured["filters"] == {"space_id": "7"}
    finally:
        agent._CURRENT_SPACE.reset(token)

    captured.clear()
    agent._tool_search_kb("知识库里讲了 RAG 吗")
    assert "filters" not in captured or captured["filters"] is None


def test_agent_request_forwards_space(client, monkeypatch):
    """POST /agent 的 space_id 透传到 run_agent。"""
    import backend.agent as agent_module

    captured = {}

    def fake_run_agent(question, **kwargs):
        captured["space_id"] = kwargs.get("space_id")
        return {"answer": "ok", "steps": [], "status": "ok", "role": "general",
                "role_label": "通用助手"}

    monkeypatch.setattr(agent_module, "run_agent", fake_run_agent)
    r = client.post("/agent", json={"question": "q", "space_id": 5})
    assert r.status_code == 200
    assert captured["space_id"] == 5
    assert client.post("/agent", json={"question": "q", "space_id": -1}).status_code == 400


def test_export_forwards_space(client):
    """GET /export 与 /export/markdown 按 space_id 过滤文档。"""
    a = _add_doc("A", space_id=0)
    b = _add_doc("B", space_id=7)
    c = _add_doc("C", space_id=7)

    all_json = client.get("/export").json()
    assert len(all_json["documents"]) == 3

    space_json = client.get("/export", params={"space_id": 7}).json()
    assert {d["id"] for d in space_json["documents"]} == {b, c}

    ungrouped_json = client.get("/export", params={"space_id": 0}).json()
    assert {d["id"] for d in ungrouped_json["documents"]} == {a}

    assert client.get("/export", params={"space_id": -1}).status_code == 400
    assert client.get("/export/markdown", params={"space_id": 7}).status_code == 200


def test_mcp_search_kb_forwards_space(monkeypatch):
    """MCP search_kb/ask_kb 的 space_id 透传到检索。"""
    from backend import hybrid_search as hs

    captured = {}

    def fake_search(query, top_k=3, use_rerank=False, user_id=None, filters=None):
        captured["search"] = filters
        return []

    monkeypatch.setattr(hs, "hybrid_search", fake_search)

    import backend.mcp_server as mcp_server
    mcp_server._search_kb_impl("q", top_k=5, space_id=7)
    assert captured["search"] == {"space_id": "7"}

    captured.clear()
    mcp_server._search_kb_impl("q", top_k=5)
    assert captured["search"] is None
