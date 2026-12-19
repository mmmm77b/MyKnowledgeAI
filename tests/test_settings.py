"""设置页数据源 GET /settings 的测试（壳子：只读快照）。"""

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_settings_shape(client):
    r = client.get("/settings")
    assert r.status_code == 200
    data = r.json()
    assert set(data) == {"model", "retrieval", "system", "account"}
    assert "provider" in data["model"] and "model" in data["model"]
    assert "rerank" in data["retrieval"]
    assert "rate_limit" in data["system"]
    assert "auth_enabled" in data["system"]


def test_settings_reflects_env(client, monkeypatch):
    monkeypatch.setenv("MKAI_RERANK", "0")
    monkeypatch.setenv("MKAI_SEMANTIC_CHUNK", "1")
    data = client.get("/settings").json()
    assert data["retrieval"]["rerank"] is False
    assert data["retrieval"]["semantic_chunk"] is True


def test_mcp_endpoints(client, monkeypatch):
    from backend import mcp_client
    monkeypatch.setattr(mcp_client, "load_config", lambda: [
        {"name": "echo", "command": "python", "args": ["x.py"], "enabled": True}])
    r = client.get("/mcp/servers")
    assert r.status_code == 200
    assert r.json()["servers"][0]["name"] == "echo"

    monkeypatch.setattr(mcp_client, "list_all_tools", lambda: [
        {"server": "echo", "name": "echo", "description": "d", "input_schema": {}}])
    r = client.get("/mcp/tools")
    assert r.status_code == 200
    assert r.json()["total"] == 1

    r = client.post("/mcp/refresh")
    assert r.status_code == 200
    assert "tools" in r.json()
