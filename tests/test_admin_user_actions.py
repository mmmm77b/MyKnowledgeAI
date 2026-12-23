"""管理员重置密码与强制下线（POST /auth/users/{id}/reset-password|force-logout）。"""

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _register(client, username, password="password123"):
    r = client.post("/auth/register", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _login(client, username, password):
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def _setup(client):
    admin_id = _register(client, "boss")
    staff_id = _register(client, "staff")
    admin = _login(client, "boss", "password123")
    staff = _login(client, "staff", "password123")
    return admin_id, staff_id, admin, staff


def test_admin_reset_password_revokes_sessions(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    _, staff_id, admin, staff = _setup(client)
    assert client.get("/auth/me", headers=staff).status_code == 200

    # 普通用户不能调用
    r = client.post(f"/auth/users/{staff_id}/reset-password", headers=staff,
                    json={"new_password": "newpass1234"})
    assert r.status_code == 403

    # 弱密码 400、用户不存在 404
    r = client.post(f"/auth/users/{staff_id}/reset-password", headers=admin,
                    json={"new_password": "123"})
    assert r.status_code == 400
    r = client.post("/auth/users/99999/reset-password", headers=admin,
                    json={"new_password": "newpass1234"})
    assert r.status_code == 404

    r = client.post(f"/auth/users/{staff_id}/reset-password", headers=admin,
                    json={"new_password": "newpass1234"})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True and data["user_id"] == staff_id
    assert data["username"] == "staff" and data["tokens_revoked"] is True
    assert "newpass1234" not in r.text

    # 旧 token 立即失效、旧密码登录失败、新密码可登录
    assert client.get("/auth/me", headers=staff).status_code == 401
    assert client.post("/auth/login", json={"username": "staff", "password": "password123"}).status_code == 401
    new_staff = _login(client, "staff", "newpass1234")
    r = client.get("/auth/me", headers=new_staff)
    assert r.status_code == 200 and r.json()["user"]["username"] == "staff"
    # 管理员自己的会话不受影响
    assert client.get("/auth/me", headers=admin).status_code == 200


def test_admin_force_logout_revokes_token_only(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    admin_id, staff_id, admin, staff = _setup(client)

    # 普通用户不能强制下线别人；不存在 404
    r = client.post(f"/auth/users/{admin_id}/force-logout", headers=staff)
    assert r.status_code == 403
    r = client.post("/auth/users/99999/force-logout", headers=admin)
    assert r.status_code == 404

    r = client.post(f"/auth/users/{staff_id}/force-logout", headers=admin)
    assert r.status_code == 200
    data = r.json()
    assert data == {"ok": True, "user_id": staff_id, "username": "staff",
                    "tokens_revoked": True}

    assert client.get("/auth/me", headers=staff).status_code == 401
    # 密码没变，可重新登录拿新 token
    again = _login(client, "staff", "password123")
    assert client.get("/auth/me", headers=again).status_code == 200
    assert client.get("/auth/me", headers=admin).status_code == 200


def test_admin_reset_password_allowed_when_auth_disabled(client, monkeypatch):
    """单机未开鉴权时视作管理员（兼容本地模式）。"""
    monkeypatch.delenv("MKAI_AUTH", raising=False)
    uid = _register(client, "solo")
    r = client.post(f"/auth/users/{uid}/reset-password",
                    json={"new_password": "newpass1234"})
    assert r.status_code == 200
    assert r.json()["tokens_revoked"] is True
    # 能凭新密码登录（未开鉴权不影响 /auth/login 本身）
    r = client.post("/auth/login", json={"username": "solo", "password": "newpass1234"})
    assert r.status_code == 200 and r.json()["token"]
    # 强制下线同样可用
    r = client.post(f"/auth/users/{uid}/force-logout")
    assert r.status_code == 200 and r.json()["tokens_revoked"] is True
