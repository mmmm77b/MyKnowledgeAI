"""管理接口权限校验（require_admin）+ 上传大小限制。"""

import io

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _register(client, username):
    r = client.post("/auth/register", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    r = client.post("/auth/login", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_admin_routes_open_when_auth_disabled(client, monkeypatch):
    """未开鉴权（本地单机）→ 视作管理员，管理接口可用。"""
    monkeypatch.setattr("backend.app_settings.save", lambda cfg: None)
    assert client.put("/settings", json={"rerank": True}).status_code == 200


def test_admin_routes_forbid_normal_user(client, monkeypatch):
    """开鉴权后，普通用户访问管理接口一律 403；管理员可过权限校验。"""
    monkeypatch.setenv("MKAI_AUTH", "1")
    admin = _register(client, "boss")
    user = _register(client, "staff")

    cases = [
        ("post", "/db/backup", {}),
        ("post", "/db/restore", {"json": {"name": "x"}}),
        ("post", "/db/vacuum", {}),
        ("put", "/settings", {"json": {"rerank": True}}),
        ("post", "/settings/email/test", {}),
        ("put", "/llm/config", {"json": {}}),
        ("post", "/sources", {"json": {}}),
        ("put", "/sources/x", {"json": {}}),
        ("delete", "/sources/x", {}),
        ("put", "/scheduler", {"json": {}}),
        ("post", "/scheduler/run-now", {}),
    ]
    for method, path, kwargs in cases:
        resp = getattr(client, method)(path, headers=user, **kwargs)
        assert resp.status_code == 403, f"{method} {path} → {resp.status_code}"

    # 管理员能通过权限校验（业务返回 200 即可，不关心具体值）
    monkeypatch.setattr("backend.app_settings.save", lambda cfg: None)
    resp = client.put("/settings", headers=admin, json={"rerank": True})
    assert resp.status_code == 200
    # 管理员过了权限校验；未配置 SMTP 时业务返回 400（而不是 403）
    resp = client.post("/settings/email/test", headers=admin)
    assert resp.status_code == 400


def test_upload_size_limit(client, monkeypatch):
    """超过 MKAI_MAX_UPLOAD_MB 的文件返回 413。"""
    monkeypatch.setenv("MKAI_MAX_UPLOAD_MB", "1")
    big = b"a" * (1024 * 1024 + 1)
    resp = client.post("/documents/upload",
                       files={"file": ("big.txt", io.BytesIO(big), "text/plain")})
    assert resp.status_code == 413


def test_upload_ok_within_limit(client, monkeypatch):
    """大小限制内的正常上传仍然成功（mock 切片与笔记，避免真调 Ollama）。"""
    from backend import main as main_mod
    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    monkeypatch.setattr("backend.summarize.build_note",
                        lambda title, text: {"tldr": "t", "points": [], "lecture": ""})
    small = b"hello RAG world " * 20
    resp = client.post("/documents/upload",
                       files={"file": ("ok.txt", io.BytesIO(small), "text/plain")})
    assert resp.status_code == 200
    assert resp.json()["document_id"] > 0
