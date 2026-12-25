"""认证（可选开关）+ 用户 + 简易 JWT。

开开关：环境变量 MKAI_AUTH=1（默认 0 = 单机不鉴权）。
- 账号存 SQLite users 表（password 用 pbkdf2_hmac 哈希，不自引依赖）
- token 是自己签的 HS256 JWT（header.payload.signature，base64url）
- 密钥：MKAI_AUTH_SECRET；没设就生成一个存 data/.auth_secret

注意：数据已按 user_id 隔离（documents/sessions/spaces/学习/记忆等）；
开鉴权后由中间件解析 token 并注入 request.state.user。
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from backend.database import get_connection

try:
    from fastapi_users.password import PasswordHelper
    _PASSWORD_HELPER = PasswordHelper()
except Exception:  # 未安装 fastapi-users 时退回自研 pbkdf2
    _PASSWORD_HELPER = None

BASE_DIR = Path(__file__).resolve().parent.parent
from backend.database import DATA_DIR
SECRET_FILE = DATA_DIR / ".auth_secret"

TOKEN_TTL_SECONDS = 7 * 24 * 3600   # token 有效期 7 天
PBKDF2_ITERATIONS = 120_000

MIN_PASSWORD_LEN = 8

# 常见弱口令黑名单（小写比较；仅拦截最常见的，不做复杂强度规则）
COMMON_WEAK_PASSWORDS = {
    "12345678", "123456789", "1234567890", "password", "password1",
    "qwerty123", "11111111", "88888888", "00000000", "abcdefgh",
    "admin123", "iloveyou", "letmein1", "welcome1",
}


def validate_password_strength(password):
    """密码强度校验：至少 8 位 + 拒绝常见弱口令。返回 (ok, reason)。"""
    if len(password or "") < MIN_PASSWORD_LEN:
        return False, f"密码至少 {MIN_PASSWORD_LEN} 位"
    if (password or "").lower() in COMMON_WEAK_PASSWORDS:
        return False, "密码太简单，请换一个"
    return True, ""


def auth_enabled():
    """是否开启鉴权。MKAI_AUTH=1 开。"""
    return os.environ.get("MKAI_AUTH", "0") == "1"


def _get_secret():
    env = os.environ.get("MKAI_AUTH_SECRET")
    if env:
        return env.encode("utf-8")
    # 没设就持久化一个随机密钥（data/.auth_secret，不进 git）
    if SECRET_FILE.exists():
        return SECRET_FILE.read_bytes().strip()
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32).encode("utf-8")
    SECRET_FILE.write_bytes(key)
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return key


# ---------------------------------------------------------------- 密码

def hash_password(password: str) -> str:
    """密码哈希：优先 fastapi-users PasswordHelper（Argon2）；未装则退回 pbkdf2。"""
    if _PASSWORD_HELPER is not None:
        return _PASSWORD_HELPER.hash(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt, PBKDF2_ITERATIONS)
    return salt.hex() + "$" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    if _PASSWORD_HELPER is not None:
        try:
            ok, _ = _PASSWORD_HELPER.verify_and_update(password, stored)
            if ok:
                return True
        except Exception:
            pass   # 老 PBKDF2 哈希不认识 → 走下面兼容校验
    try:
        salt_hex, hash_hex = stored.split("$", 1)
        salt = bytes.fromhex(salt_hex)
    except (ValueError, AttributeError):
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt, PBKDF2_ITERATIONS)
    return hmac.compare_digest(digest.hex(), hash_hex)


def needs_rehash(stored: str) -> bool:
    """老 PBKDF2 哈希（salt$hash）→ 登录成功后升级成 Argon2。"""
    return _PASSWORD_HELPER is not None and not str(stored or "").startswith("$argon")


# ---------------------------------------------------------------- 用户

def create_user(username: str, password: str):
    """建用户。用户名已存在返回 None。"""
    conn = get_connection()
    try:
        try:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, hash_password(password)),
            )
            conn.commit()
            return cur.lastrowid
        except Exception:
            conn.rollback()
            return None
    finally:
        conn.close()


def get_user_by_username(username: str):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, is_admin, disabled FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user(user_id: int):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, username, password_hash, is_admin, disabled FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_password(user_id: int, new_password: str):
    """改密码（pbkdf2 哈希）。"""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(new_password), user_id),
        )
        conn.commit()
    finally:
        conn.close()


def count_users():
    conn = get_connection()
    try:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------- JWT (HS256)

def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(message: bytes) -> str:
    return _b64e(hmac.new(_get_secret(), message, hashlib.sha256).digest())


def create_token(user_id: int, username: str, ttl_seconds: int = TOKEN_TTL_SECONDS) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    tv = _token_version(user_id)
    payload = {"sub": user_id, "username": username, "iat": now,
               "exp": now + ttl_seconds, "tv": tv}
    h = _b64e(json.dumps(header, separators=(",", ":")).encode())
    p = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = _sign(f"{h}.{p}".encode())
    return f"{h}.{p}.{sig}"


def _token_version(user_id: int) -> int:
    """当前用户的 token_version（没有/老库 → 0）。"""
    conn = get_connection()
    try:
        row = conn.execute("SELECT token_version FROM users WHERE id = ?",
                           (user_id,)).fetchone()
        if not row:
            return 0
        return int(row["token_version"] or 0)
    except Exception:
        return 0
    finally:
        conn.close()


def bump_token_version(user_id: int):
    """使该用户已签发的所有 token 失效（改密码/禁用/登出时调）。"""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE users SET token_version = COALESCE(token_version, 0) + 1 WHERE id = ?",
            (user_id,),
        )
        conn.commit()
    finally:
        conn.close()


def is_token_revoked(payload: dict) -> bool:
    """token 里的 tv 和库里当前 token_version 不一致 → 已被吊销。"""
    uid = payload.get("sub")
    if uid is None:
        return True
    return int(payload.get("tv", 0) or 0) != _token_version(uid)


def decode_token(token: str):
    """校验签名 + 过期。成功返回 payload dict，否则 None。"""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    h, p, sig = parts
    expected = _sign(f"{h}.{p}".encode())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_b64d(p).decode("utf-8"))
    except Exception:
        return None
    if payload.get("exp", 0) < int(time.time()):
        return None
    return payload
