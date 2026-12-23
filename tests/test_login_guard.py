"""登录失败限流（login_guard）：环境变量阈值、锁定/恢复、HTTP 429、Redis 共享与回退。"""

from fastapi.testclient import TestClient

from backend import login_guard
from backend.main import app


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.ttls = {}

    def incr(self, key):
        self.data[key] = int(self.data.get(key, 0)) + 1
        return self.data[key]

    def expire(self, key, ttl):
        self.ttls[key] = int(ttl)
        return True

    def get(self, key):
        value = self.data.get(key)
        return str(value) if value is not None else None

    def ttl(self, key):
        return self.ttls.get(key, -1)

    def delete(self, key):
        existed = key in self.data
        self.data.pop(key, None)
        self.ttls.pop(key, None)
        return 1 if existed else 0


def test_login_guard_env_defaults_and_bounds(monkeypatch):
    for key in ("MKAI_LOGIN_MAX_FAILS", "MKAI_LOGIN_LOCK_SECONDS"):
        monkeypatch.delenv(key, raising=False)
    assert login_guard.max_fails() == 5
    assert login_guard.lock_seconds() == 600

    monkeypatch.setenv("MKAI_LOGIN_MAX_FAILS", "3")
    monkeypatch.setenv("MKAI_LOGIN_LOCK_SECONDS", "120")
    assert login_guard.max_fails() == 3
    assert login_guard.lock_seconds() == 120

    for bad in ("0", "-1", "abc", "101", "  "):
        monkeypatch.setenv("MKAI_LOGIN_MAX_FAILS", bad)
        assert login_guard.max_fails() == 5
    for bad in ("0", "-5", "abc", "999999"):
        monkeypatch.setenv("MKAI_LOGIN_LOCK_SECONDS", bad)
        assert login_guard.lock_seconds() == 600


def test_login_guard_locks_recovers_and_clears(monkeypatch):
    monkeypatch.setenv("MKAI_LOGIN_MAX_FAILS", "3")
    monkeypatch.setenv("MKAI_LOGIN_LOCK_SECONDS", "60")
    monkeypatch.delenv("MKAI_REDIS_URL", raising=False)

    assert login_guard.can_attempt("alice", now=1000) is True
    login_guard.record_fail("  alice  ", now=1000)
    login_guard.record_fail("alice", now=1001)
    assert login_guard.can_attempt("alice", now=1001) is True
    assert login_guard.remaining_lock("alice", now=1001) == 0

    login_guard.record_fail("alice", now=1002)
    assert login_guard.can_attempt("alice", now=1002) is False
    assert login_guard.remaining_lock("alice", now=1002) == 60
    # 其他用户名不受影响
    assert login_guard.can_attempt("bob", now=1002) is True
    # 到达锁定时长后恢复
    assert login_guard.can_attempt("alice", now=1062) is True
    assert login_guard.remaining_lock("alice", now=1062) == 0

    # 登录成功清理失败记录
    login_guard.record_fail("carol", now=2000)
    login_guard.record_fail("carol", now=2001)
    login_guard.clear("carol")
    assert login_guard.can_attempt("carol", now=2001) is True
    login_guard.record_fail("carol", now=2002)
    assert login_guard.can_attempt("carol", now=2002) is True


def test_login_guard_redis_shared_and_fallback(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setenv("MKAI_REDIS_URL", "redis://example:6379/0")
    monkeypatch.setenv("MKAI_LOGIN_MAX_FAILS", "2")
    monkeypatch.setenv("MKAI_LOGIN_LOCK_SECONDS", "90")
    monkeypatch.setattr(login_guard, "_redis_client", lambda: fake)

    login_guard.record_fail("dave")
    assert fake.data["mkai:login:fail:dave"] == 1
    assert fake.ttls["mkai:login:fail:dave"] == 90
    assert login_guard.can_attempt("dave") is True
    login_guard.record_fail("dave")
    assert login_guard.can_attempt("dave") is False
    assert login_guard.remaining_lock("dave") == 90
    login_guard.clear("dave")
    assert login_guard.can_attempt("dave") is True

    # Redis 不可用 → 自动回退进程内计数
    def broken():
        raise RuntimeError("redis down")

    monkeypatch.setattr(login_guard, "_redis_client", broken)
    login_guard.record_fail("erin")
    login_guard.record_fail("erin")
    assert login_guard.can_attempt("erin") is False


def test_login_http_returns_429_with_retry_after(test_db):
    with TestClient(app) as c:
        r = c.post("/auth/register", json={"username": "locky", "password": "password123"})
        assert r.status_code in (200, 409)
        for _ in range(5):
            r = c.post("/auth/login", json={"username": "locky", "password": "wrong"})
            assert r.status_code == 401
        r = c.post("/auth/login", json={"username": "locky", "password": "password123"})
        assert r.status_code == 429
        body = r.json()
        assert "登录尝试次数过多" in body["detail"]
        assert "10 分钟" in body["detail"]
        assert int(r.headers.get("Retry-After", "0")) >= 1


def test_login_http_success_clears_failures(test_db):
    with TestClient(app) as c:
        r = c.post("/auth/register", json={"username": "resetme", "password": "password123"})
        assert r.status_code in (200, 409)
        for _ in range(4):
            assert c.post("/auth/login", json={
                "username": "resetme", "password": "wrong"}).status_code == 401
        ok = c.post("/auth/login", json={
            "username": "resetme", "password": "password123"})
        assert ok.status_code == 200
        # 成功后计数清零：再错 4 次仍不会 429
        for _ in range(4):
            assert c.post("/auth/login", json={
                "username": "resetme", "password": "wrong"}).status_code == 401
