"""认证（auth）：密码哈希 / JWT / 注册登录 / 鉴权中间件。"""

import pytest
from fastapi.testclient import TestClient

from backend import auth
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------- 密码

def test_hash_and_verify_password():
    h = auth.hash_password("secret123")
    assert auth.verify_password("secret123", h) is True
    assert auth.verify_password("wrong", h) is False


def test_verify_password_bad_format():
    assert auth.verify_password("x", "not-a-hash") is False


def test_hash_uses_fastapi_users_password_helper_when_installed():
    if auth._PASSWORD_HELPER is None:
        pytest.skip("fastapi-users 未安装")
    h = auth.hash_password("secret123")
    assert h.startswith("$argon2")
    assert auth.verify_password("secret123", h) is True
    assert auth.verify_password("wrong", h) is False


def test_verify_password_accepts_legacy_pbkdf2_and_marks_rehash():
    import hashlib
    import secrets

    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", b"legacy-pass", salt, auth.PBKDF2_ITERATIONS)
    stored = salt.hex() + "$" + digest.hex()
    assert auth.verify_password("legacy-pass", stored) is True
    assert auth.needs_rehash(stored) is True
    assert auth.needs_rehash(auth.hash_password("new-pass")) is False


def test_login_upgrades_legacy_pbkdf2_hash_to_argon2(client, test_db):
    import hashlib
    import secrets
    from backend.database import get_connection

    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", b"legacy-pass", salt, auth.PBKDF2_ITERATIONS)
    stored = salt.hex() + "$" + digest.hex()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, disabled) VALUES (?, ?, 0, 0)",
            ("legacy-user", stored),
        )
        conn.commit()
    finally:
        conn.close()

    r = client.post("/auth/login", json={"username": "legacy-user", "password": "legacy-pass"})
    assert r.status_code == 200
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username = 'legacy-user'"
        ).fetchone()
    finally:
        conn.close()
    assert row["password_hash"].startswith("$argon2")


# ---------------------------------------------------------------- JWT

def test_token_roundtrip():
    tok = auth.create_token(7, "alice")
    payload = auth.decode_token(tok)
    assert payload["sub"] == 7
    assert payload["username"] == "alice"


def test_token_tampered_rejected():
    tok = auth.create_token(7, "alice")
    assert auth.decode_token(tok + "x") is None
    assert auth.decode_token("a.b.c") is None
    assert auth.decode_token("") is None


def test_token_expired_rejected():
    tok = auth.create_token(1, "bob", ttl_seconds=-1)
    assert auth.decode_token(tok) is None


# ---------------------------------------------------------------- 注册 / 登录

def test_register_login_me(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")   # /auth/me 要走中间件 set 的 request.state.user
    r = client.post("/auth/register", json={"username": "alice", "password": "password123"})
    assert r.status_code == 200
    assert r.json()["username"] == "alice"

    # 重复注册 -> 409
    r = client.post("/auth/register", json={"username": "alice", "password": "password123"})
    assert r.status_code == 409

    # 登录
    r = client.post("/auth/login", json={"username": "alice", "password": "password123"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert token

    # 密码错 -> 401
    assert client.post("/auth/login", json={"username": "alice", "password": "nope"}).status_code == 401

    # /auth/me 带 token
    r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["user"]["username"] == "alice"


def test_register_validation(client):
    assert client.post("/auth/register", json={"username": "ab", "password": "password123"}).status_code == 400
    assert client.post("/auth/register", json={"username": "abc", "password": "1"}).status_code == 400


def test_password_strength(client):
    """密码至少 8 位 + 拒绝常见弱口令。"""
    from backend import auth
    assert auth.validate_password_strength("1234567")[0] is False
    assert auth.validate_password_strength("12345678")[0] is False   # 弱口令黑名单
    assert auth.validate_password_strength("password")[0] is False
    assert auth.validate_password_strength("a1b2c3d4")[0] is True

    # 接口层：短密码 / 弱口令 400，合法 200
    assert client.post("/auth/register",
                       json={"username": "abc", "password": "1234567"}).status_code == 400
    assert client.post("/auth/register",
                       json={"username": "abc", "password": "12345678"}).status_code == 400
    assert client.post("/auth/register",
                       json={"username": "gooduser", "password": "a1b2c3d4"}).status_code == 200


def test_auth_status_when_disabled(client):
    r = client.get("/auth/status")
    assert r.status_code == 200
    assert r.json()["auth_enabled"] is False


# ---------------------------------------------------------------- 鉴权中间件（MKAI_AUTH=1）

def test_auth_required_when_enabled(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    # 未登录 -> 401
    assert client.get("/documents").status_code == 401

    # /health 放行
    assert client.get("/health").status_code == 200

    # 注册登录拿 token
    client.post("/auth/register", json={"username": "u1x", "password": "password123"})
    token = client.post("/auth/login",
                        json={"username": "u1x", "password": "password123"}).json()["token"]

    # 带 token -> 200
    r = client.get("/documents", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_auth_401_keeps_cors_headers_for_browser(client, monkeypatch):
    """鉴权中间件返回的 401 也要带 CORS 头，否则浏览器只会看到 Failed to fetch。"""
    monkeypatch.setenv("MKAI_AUTH", "1")
    r = client.get("/auth/me", headers={"Origin": "http://127.0.0.1:5500"})
    assert r.status_code == 401
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:5500"
    assert r.headers.get("access-control-allow-credentials") == "true"
    assert "origin" in (r.headers.get("vary") or "").lower()

    r2 = client.get("/auth/me", headers={"Origin": "https://evil.example"})
    assert r2.status_code == 401
    assert "access-control-allow-origin" not in r2.headers


def test_disabled_by_default(client):
    # 默认没开鉴权 -> /documents 不需要 token
    assert client.get("/documents").status_code == 200


def test_query_token_not_accepted(client, monkeypatch):
    """token 不再接受 ?token= 查询参数（防 URL/日志/Referer 泄露）。"""
    monkeypatch.setenv("MKAI_AUTH", "1")
    client.post("/auth/register", json={"username": "u2x", "password": "password123"})
    token = client.post("/auth/login",
                        json={"username": "u2x", "password": "password123"}).json()["token"]

    # 登录已种 HttpOnly cookie → 先清掉 cookie 再测 ?token=
    client.cookies.clear()
    assert client.get("/documents", params={"token": token}).status_code == 401
    # Authorization 头正常
    assert client.get("/documents",
                      headers={"Authorization": "Bearer " + token}).status_code == 200


def test_login_sets_httponly_cookie(client, monkeypatch):
    """登录 → 后端 Set-Cookie HttpOnly；cookie 也能通过鉴权（token 不再存 localStorage）。"""
    monkeypatch.setenv("MKAI_AUTH", "1")
    client.post("/auth/register", json={"username": "u4x", "password": "password123"})
    r = client.post("/auth/login", json={"username": "u4x", "password": "password123"})
    sc = r.headers.get("set-cookie", "")
    assert "mkai_token=" in sc
    assert "httponly" in sc.lower()

    # 不带 Authorization 头、只靠 cookie → 200
    assert client.get("/documents").status_code == 200

    # logout 清 cookie + 吊销
    r2 = client.post("/auth/logout")
    assert r2.status_code == 200
    assert "mkai_token=" in r2.headers.get("set-cookie", "")
    assert client.get("/documents").status_code == 401


def test_auth_responses_no_store(client, monkeypatch):
    """登录/注册响应带 Cache-Control: no-store，防止含 token 的响应被缓存。"""
    monkeypatch.setenv("MKAI_AUTH", "1")
    r = client.post("/auth/register", json={"username": "u3x", "password": "password123"})
    assert r.headers.get("cache-control") == "no-store"
    r = client.post("/auth/login", json={"username": "u3x", "password": "password123"})
    assert r.headers.get("cache-control") == "no-store"


def test_register_can_be_disabled(client, monkeypatch):
    """MKAI_ALLOW_REGISTER=0 时公开注册返回 403。"""
    monkeypatch.setenv("MKAI_ALLOW_REGISTER", "0")
    r = client.post("/auth/register", json={"username": "nobody", "password": "password123"})
    assert r.status_code == 403

    monkeypatch.setenv("MKAI_ALLOW_REGISTER", "1")
    r = client.post("/auth/register", json={"username": "someone", "password": "password123"})
    assert r.status_code == 200


def test_users_table_exists(test_db):
    from backend.database import get_connection, get_schema_version

    assert get_schema_version() >= 2
    conn = get_connection()
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='users'")]
        assert names
    finally:
        conn.close()
