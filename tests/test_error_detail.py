"""内部异常不外泄：HTTP 500/502/解析失败的 detail 不回传异常类型与消息。"""

import io
import logging

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _assert_no_leak(resp, secret="secret-internal-detail"):
    body = resp.json()
    detail = str(body.get("detail") or "")
    assert secret not in detail
    assert "RuntimeError" not in detail
    assert "OSError" not in detail
    assert "Traceback" not in detail
    # detail 里带 request_id，便于对照服务日志排查
    rid = resp.headers.get("X-Request-ID")
    assert rid
    assert rid in detail
    assert body.get("request_id") == rid


def test_llm_test_failure_detail_is_generic(client, monkeypatch, caplog):
    from backend import llm

    def boom(prompt, think=None):
        raise RuntimeError("secret-internal-detail http://10.0.0.1:11434")

    monkeypatch.setattr(llm, "chat_with_llm", boom)
    with caplog.at_level(logging.ERROR):
        r = client.post("/llm/test")
    assert r.status_code == 502
    _assert_no_leak(r)
    assert "secret-internal-detail" in caplog.text   # 完整异常仍进服务日志


def test_llm_vision_failure_detail_is_generic(client, monkeypatch):
    from backend import llm

    def boom(prompt, data):
        raise RuntimeError("secret-internal-detail vision upstream")

    monkeypatch.setattr(llm, "chat_with_vision", boom)
    r = client.post("/llm/vision", json={"prompt": "看图", "image_base64": "aGVsbG8="})
    assert r.status_code == 502
    _assert_no_leak(r)


def test_db_backup_and_vacuum_failure_detail_is_generic(client, monkeypatch):
    from backend import db_backup

    def boom(reason="manual"):
        raise OSError("secret-internal-detail disk full")

    monkeypatch.setattr(db_backup, "backup_now", boom)
    r = client.post("/db/backup")
    assert r.status_code == 500
    _assert_no_leak(r)

    def boom_vacuum():
        raise OSError("secret-internal-detail vacuum")

    monkeypatch.setattr(db_backup, "vacuum", boom_vacuum)
    r2 = client.post("/db/vacuum")
    assert r2.status_code == 500
    _assert_no_leak(r2)


def test_db_restore_unexpected_failure_detail_is_generic(client, monkeypatch):
    from backend import db_backup

    def boom(name):
        raise RuntimeError("secret-internal-detail restore")

    monkeypatch.setattr(db_backup, "restore", boom)
    r = client.post("/db/restore", json={"name": "knowledge-x.db"})
    assert r.status_code == 500
    _assert_no_leak(r)


def test_upload_parse_unexpected_failure_detail_is_generic(client, monkeypatch):
    from backend import doc_parse

    def boom(name, data):
        raise RuntimeError("secret-internal-detail pypdf")

    monkeypatch.setattr(doc_parse, "extract_text", boom)
    r = client.post("/documents/upload",
                    files={"file": ("x.txt", io.BytesIO(b"hello world " * 20), "text/plain")})
    assert r.status_code == 400
    _assert_no_leak(r)


def test_upload_parse_value_error_keeps_user_message(client, monkeypatch):
    from backend import doc_parse

    def bad(name, data):
        raise ValueError("文件编码必须为 UTF-8 或 GBK/GB18030")

    monkeypatch.setattr(doc_parse, "extract_text", bad)
    r = client.post("/documents/upload",
                    files={"file": ("x.txt", io.BytesIO(b"hello world " * 20), "text/plain")})
    assert r.status_code == 400
    assert "文件编码必须为 UTF-8" in r.json()["detail"]


def test_video_ingest_unexpected_failure_detail_is_generic(client, monkeypatch):
    from backend import video_source

    def boom(url):
        raise RuntimeError("secret-internal-detail ytdlp")

    monkeypatch.setattr(video_source, "fetch_subtitles", boom)
    r = client.post("/videos/ingest", json={"url": "https://example.com/v"})
    assert r.status_code == 400
    _assert_no_leak(r)


def test_agent_failure_detail_is_generic(client, monkeypatch):
    from backend import agent

    def boom(question, **kwargs):
        raise RuntimeError("secret-internal-detail langgraph")

    monkeypatch.setattr(agent, "run_agent", boom)
    r = client.post("/agent", json={"question": "测试问题"})
    assert r.status_code == 500
    _assert_no_leak(r)
    # 失败仍然落一条运行记录
    runs = client.get("/agent/runs").json()["runs"]
    assert runs and runs[0]["status"] == "error"


def test_internal_error_helper_without_request(caplog):
    from backend import main

    with caplog.at_level(logging.ERROR):
        exc = main._internal_error("备份失败", ValueError("secret-internal-detail"), None)
    assert exc.status_code == 500
    assert exc.detail == "备份失败，请查看服务日志"
    assert "secret-internal-detail" in caplog.text


def test_chat_stream_error_event_is_generic(client, monkeypatch, caplog):
    """SSE 对话错误事件不回传异常类型/消息，只给通用文案 + request_id。"""
    from backend import main

    def boom(**kwargs):
        raise RuntimeError("secret-internal-detail ollama http://10.0.0.1:11434")
        yield  # pragma: no cover —— 保持生成器语义

    monkeypatch.setattr(main, "answer_question_stream", boom)
    with caplog.at_level(logging.ERROR):
        r = client.post("/chat/stream", json={"question": "测试问题"})
    assert r.status_code == 200
    text = r.text
    assert "生成回答失败" in text
    assert "secret-internal-detail" not in text
    assert "RuntimeError" not in text
    rid = r.headers.get("X-Request-ID")
    assert rid
    assert rid in text
    assert "secret-internal-detail" in caplog.text   # 完整异常仍进服务日志
