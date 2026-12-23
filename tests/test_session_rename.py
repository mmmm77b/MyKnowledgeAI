"""会话重命名 PATCH /sessions/{id} 测试：去空白合并、长度校验、归属隔离。"""

import pytest
from fastapi.testclient import TestClient

from backend import session_store
from backend.main import MAX_SESSION_TITLE_LEN, app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_rename_session_trims_and_collapses_whitespace(client):
    sid = client.post("/sessions", json={"title": "旧标题"}).json()["id"]
    r = client.patch(f"/sessions/{sid}", json={"title": "  新的   会话\t标题  "})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "id": sid, "title": "新的 会话 标题"}
    sessions = client.get("/sessions").json()["sessions"]
    assert next(s for s in sessions if s["id"] == sid)["title"] == "新的 会话 标题"
    assert session_store.get_session(sid)["title"] == "新的 会话 标题"


def test_rename_session_validation(client):
    sid = client.post("/sessions", json={"title": "旧标题"}).json()["id"]
    for bad in ("", "   ", "\n\t"):
        r = client.patch(f"/sessions/{sid}", json={"title": bad})
        assert r.status_code == 400
        assert "不能为空" in r.json()["detail"]
    too_long = "长" * (MAX_SESSION_TITLE_LEN + 1)
    r = client.patch(f"/sessions/{sid}", json={"title": too_long})
    assert r.status_code == 400
    assert "最多" in r.json()["detail"] or "不能超过" in r.json()["detail"]
    # 恰好 60 字允许
    ok_title = "字" * MAX_SESSION_TITLE_LEN
    r = client.patch(f"/sessions/{sid}", json={"title": ok_title})
    assert r.status_code == 200 and r.json()["title"] == ok_title
    # 缺少 title 字段按空串处理 → 400
    assert client.patch(f"/sessions/{sid}", json={}).status_code == 400


def test_rename_session_only_owner_and_missing(client):
    mine = client.post("/sessions", json={"title": "我的"}).json()["id"]
    other = session_store.create_session(title="别人的", user_id=99)
    assert client.patch(f"/sessions/{other}", json={"title": "改名"}).status_code == 404
    assert session_store.get_session(other)["title"] == "别人的"
    assert client.patch("/sessions/99999", json={"title": "改名"}).status_code == 404
    assert client.patch(f"/sessions/{mine}", json={"title": "我的新标题"}).status_code == 200
