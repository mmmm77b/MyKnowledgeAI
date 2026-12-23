import pytest

from backend import database


@pytest.fixture(autouse=True)
def _reset_ratelimit():
    """测试间共享进程内限流计数 → 每个测试前清空，避免累计超限误报 429。"""
    from backend import ratelimit
    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture(autouse=True)
def _reset_login_guard():
    """测试间共享登录失败计数 → 每个测试前清空，避免跨用例锁号。"""
    from backend import login_guard
    login_guard.reset()
    yield
    login_guard.reset()


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    db_path = tmp_path / "knowledge.db"
    monkeypatch.setattr(database, "DB_PATH", db_path)
    database.init_db()
    return database
