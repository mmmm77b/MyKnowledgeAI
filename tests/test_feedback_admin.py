"""反馈（赞/踩）+ 用户管理（管理员）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_feedback_flow(client):
    r = client.post("/feedback", json={"question": "q", "answer": "a",
                                        "rating": 1, "comment": "good"})
    assert r.status_code == 200
    client.post("/feedback", json={"question": "q", "answer": "a", "rating": -1})

    s = client.get("/feedback/stats").json()
    assert s == {"likes": 1, "dislikes": 1, "total": 2}


def test_feedback_bad_rating(client):
    assert client.post("/feedback", json={"rating": 5}).status_code == 400


def _reg(client, name):
    r = client.post("/auth/register", json={"username": name, "password": "pw1234"})
    assert r.status_code == 200
    uid = r.json()["id"]
    tok = client.post("/auth/login", json={"username": name, "password": "pw1234"}).json()["token"]
    return uid, {"Authorization": "Bearer " + tok}


def test_first_user_is_admin_and_admin_only_api(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _, ha = _reg(client, "alice")
    _, hb = _reg(client, "bobby")

    r = client.get("/auth/users", headers=ha)
    assert r.status_code == 200
    users = r.json()["users"]
    assert any(u["username"] == "alice" and u["is_admin"] for u in users)
    assert client.get("/auth/users", headers=hb).status_code == 403


def test_admin_disable_user_then_login_403(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _, ha = _reg(client, "alice")
    b_uid, _ = _reg(client, "bobby")

    r = client.patch(f"/auth/users/{b_uid}", json={"disabled": True}, headers=ha)
    assert r.status_code == 200

    r = client.post("/auth/login", json={"username": "bobby", "password": "pw1234"})
    assert r.status_code == 403


def test_admin_promote_and_delete_user(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _, ha = _reg(client, "alice")
    b_uid, hb = _reg(client, "bobby")

    assert client.patch(f"/auth/users/{b_uid}", json={"is_admin": True}, headers=ha).status_code == 200
    # 升管理员后 bobby 也能看用户列表
    assert client.get("/auth/users", headers=hb).status_code == 200

    assert client.delete(f"/auth/users/{b_uid}", headers=ha).status_code == 200
    assert not any(u["id"] == b_uid for u in client.get("/auth/users", headers=ha).json()["users"])


def test_user_admin_when_auth_disabled(client):
    # 没开鉴权：本地单机 → 视作管理员，可以列用户
    assert client.get("/auth/users").status_code == 200


def test_admin_create_user(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _, ha = _reg(client, "alice")

    r = client.post("/auth/users", json={"username": "carol", "password": "pw1234",
                                          "is_admin": False}, headers=ha)
    assert r.status_code == 200
    assert r.json()["username"] == "carol"

    # 新建的能登录
    r = client.post("/auth/login", json={"username": "carol", "password": "pw1234"})
    assert r.status_code == 200

    # 重名 409 / 密码太短 400
    assert client.post("/auth/users", json={"username": "carol", "password": "pw1234"},
                       headers=ha).status_code == 409
    assert client.post("/auth/users", json={"username": "dave", "password": "x"},
                       headers=ha).status_code == 400


def test_admin_create_user_requires_admin(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _reg(client, "alice")
    _, hb = _reg(client, "bobby")
    r = client.post("/auth/users", json={"username": "carol", "password": "pw1234"},
                    headers=hb)
    assert r.status_code == 403


def test_admin_create_user_when_auth_disabled(client):
    r = client.post("/auth/users", json={"username": "solo", "password": "pw1234"})
    assert r.status_code == 200
    assert any(u["username"] == "solo" for u in client.get("/auth/users").json()["users"])


def test_feedback_list_returns_records(client):
    client.post("/feedback", json={"question": "q1", "answer": "a", "rating": 1})
    client.post("/feedback", json={"question": "q2", "answer": "a", "rating": -1})
    r = client.get("/feedback")
    assert r.status_code == 200
    items = r.json()["feedback"]
    assert len(items) == 2
    assert any(x["question"] == "q1" and x["rating"] == 1 for x in items)

def test_login_rate_limit(client, monkeypatch):
    """登录失败限流：5 次错误后第 6 次返回 429。"""
    monkeypatch.setenv("MKAI_AUTH", "1")
    client.post("/auth/register", json={"username": "bob", "password": "pw"})
    for _ in range(5):
        r = client.post("/auth/login", json={"username": "bob", "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/auth/login", json={"username": "bob", "password": "wrong"})
    assert r.status_code == 429
    # 正确密码被挡也是 429
    r = client.post("/auth/login", json={"username": "bob", "password": "pw"})
    assert r.status_code == 429
