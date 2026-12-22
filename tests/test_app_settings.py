"""应用设置（app_settings）+ 设置页 PUT /settings + 改密码 的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import app_settings
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_app_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    app_settings.save({"rerank": False, "semantic_chunk": True,
                       "rate_limit": 30, "rate_window": 15})
    assert app_settings.use_rerank() is False
    assert app_settings.semantic_chunk() is True
    assert app_settings.rate_limit() == 30
    assert app_settings.rate_window() == 15.0


def test_app_settings_env_priority(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    app_settings.save({"rerank": True, "rate_limit": 30})
    monkeypatch.setenv("MKAI_RERANK", "0")
    monkeypatch.setenv("MKAI_RATE_LIMIT", "5")
    assert app_settings.use_rerank() is False
    assert app_settings.rate_limit() == 5
    monkeypatch.delenv("MKAI_RERANK", raising=False)
    monkeypatch.delenv("MKAI_RATE_LIMIT", raising=False)


def test_put_settings_endpoint(client, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    r = client.put("/settings", json={"rerank": False, "semantic_chunk": True,
                                      "rate_limit": 10, "rate_window": 20})
    assert r.status_code == 200
    body = r.json()
    assert body["rerank"] is False
    assert body["rate_limit"] == 10
    # GET /settings 也读到
    s = client.get("/settings").json()
    assert s["retrieval"]["rerank"] is False
    assert s["system"]["rate_limit"] == 10


def test_put_settings_validation(client):
    assert client.put("/settings", json={"rate_window": 0}).status_code == 400
    assert client.put("/settings", json={"rate_limit": -1}).status_code == 400
    # 检索阈值 0~1 校验
    assert client.put("/settings", json={"retrieval_min_score": -0.1}).status_code == 400
    assert client.put("/settings", json={"retrieval_min_score": 1.5}).status_code == 400
    assert client.put("/settings", json={"retrieval_min_score": 0.35}).status_code == 200


def test_retrieval_min_score_config(tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    assert app_settings.retrieval_min_score() == 0.0   # 默认关闭

    app_settings.save({"retrieval_min_score": 0.4})
    assert app_settings.retrieval_min_score() == 0.4

    monkeypatch.setenv("MKAI_RETRIEVAL_MIN_SCORE", "0.35")
    assert app_settings.retrieval_min_score() == 0.35
    monkeypatch.delenv("MKAI_RETRIEVAL_MIN_SCORE", raising=False)

    # 非法值回退 0
    app_settings.save({"retrieval_min_score": "abc"})
    assert app_settings.retrieval_min_score() == 0.0


def test_change_password(client, monkeypatch):
    monkeypatch.setenv("MKAI_AUTH", "1")
    # 注册用户并登录拿 token
    client.post("/auth/register", json={"username": "alice", "password": "oldpassword"})
    token = client.post("/auth/login", json={"username": "alice", "password": "oldpassword"}).json()["token"]
    h = {"Authorization": "Bearer " + token}
    # 旧密码错 → 400
    r = client.post("/auth/password", json={"old_password": "wrong", "new_password": "newpassword"}, headers=h)
    assert r.status_code == 400
    # 正确改
    r = client.post("/auth/password", json={"old_password": "oldpassword", "new_password": "newpassword"}, headers=h)
    assert r.status_code == 200
    # 新密码能登录
    assert client.post("/auth/login", json={"username": "alice", "password": "newpassword"}).status_code == 200
