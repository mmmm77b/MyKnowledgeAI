"""当前用户自助改密码（POST /auth/password）的补充测试：旧 token 失效 + 清 Cookie。"""

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _register(client, username, password="oldpassword"):
    r = client.post("/auth/register", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _login(client, username, password):
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_change_password_revokes_token_and_clears_cookie(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _register(client, "alice", "oldpassword")
    old_headers = _login(client, "alice", "oldpassword")
    assert client.get("/auth/me", headers=old_headers).status_code == 200

    r = client.post("/auth/password", headers=old_headers,
                    json={"old_password": "oldpassword", "new_password": "newpassword123"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data == {"ok": True, "relogin_required": True}
    # 清 Cookie（HttpOnly token 名 mkai_token）
    cookies = r.headers.get_list("set-cookie") if hasattr(r.headers, "get_list") else []
    set_cookie = r.headers.get("set-cookie", "")
    joined = " ".join(cookies) + set_cookie
    assert "mkai_token=" in joined
    assert "Max-Age=0" in joined or "max-age=0" in joined
    # 旧 token 立即失效
    assert client.get("/auth/me", headers=old_headers).status_code == 401
    # 旧密码不能登录，新密码可以并拿到新 token
    assert client.post("/auth/login", json={"username": "alice", "password": "oldpassword"}).status_code == 401
    new_headers = _login(client, "alice", "newpassword123")
    assert client.get("/auth/me", headers=new_headers).status_code == 200


def test_change_password_validation_and_auth_disabled(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _register(client, "bob", "oldpassword")
    headers = _login(client, "bob", "oldpassword")

    r = client.post("/auth/password", headers=headers,
                    json={"old_password": "oldpassword", "new_password": "short"})
    assert r.status_code == 400 and "至少 8 位" in r.json()["detail"]

    r = client.post("/auth/password", headers=headers,
                    json={"old_password": "wrongpassword", "new_password": "newpassword123"})
    assert r.status_code == 400 and "旧密码不对" in r.json()["detail"]

    monkeypatch.delenv("MKAI_AUTH", raising=False)
    r = client.post("/auth/password",
                    json={"old_password": "oldpassword", "new_password": "newpassword123"})
    assert r.status_code == 400 and "未开启鉴权" in r.json()["detail"]
