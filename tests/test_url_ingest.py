"""网页 URL 一键收录（POST /documents/from-url）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(test_db, monkeypatch):
    from backend import ingest_pipeline, main as main_mod

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 2)
    started = {}
    monkeypatch.setattr(ingest_pipeline, "start_analyze",
                        lambda doc_id, title, text, uid: started.update(
                            {"doc_id": doc_id, "title": title, "uid": uid}))
    with TestClient(app) as c:
        c.started = started
        yield c


def test_from_url_extracts_saves_and_starts_analysis(client, monkeypatch):
    from backend import extract, database

    text = "RAG 入门教程\n" + "检索增强生成通过先检索资料再生成答案。" * 10
    monkeypatch.setattr(extract, "extract_article", lambda url: (text, "local"))

    r = client.post("/documents/from-url", json={"url": "https://example.com/rag"})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "RAG 入门教程"
    assert body["extract_backend"] == "local"
    assert body["total_chunks"] == 2
    assert body["source_url"] == "https://example.com/rag"
    assert client.started["doc_id"] == body["document_id"]

    with database.get_connection() as conn:
        row = conn.execute(
            "SELECT title, content, source_url, user_id FROM documents WHERE id = ?",
            (body["document_id"],),
        ).fetchone()
    assert row["title"] == "RAG 入门教程"
    assert row["source_url"] == "https://example.com/rag"
    assert row["content"].startswith("RAG 入门教程")
    assert row["user_id"] == 0


def test_from_url_deduplicates_same_url_or_content(client, monkeypatch):
    from backend import extract

    text = "同一篇文章内容" * 20
    monkeypatch.setattr(extract, "extract_article", lambda url: (text, "local"))

    first = client.post("/documents/from-url", json={"url": "https://example.com/a"}).json()
    second = client.post("/documents/from-url", json={"url": "https://example.com/a"}).json()
    third = client.post("/documents/from-url", json={"url": "https://example.com/b"}).json()

    assert first["document_id"] > 0
    assert second.get("duplicate") is True and second["document_id"] == first["document_id"]
    assert third.get("duplicate") is True and third["document_id"] == first["document_id"]


def test_from_url_uses_manual_text_and_title_override(client):
    r = client.post("/documents/from-url", json={
        "url": "http://93.184.216.34/article",
        "title": "我的标题",
        "text": "手动粘贴的正文内容",
    })
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "我的标题"
    assert body["extract_backend"] == "manual"


def test_from_url_rejects_bad_input(client, monkeypatch):
    from backend import extract

    assert client.post("/documents/from-url", json={"url": "  "}).status_code == 400

    # 内网地址：即使手动粘贴正文也拒绝
    r = client.post("/documents/from-url", json={
        "url": "http://127.0.0.1/secret", "text": "x"})
    assert r.status_code == 400
    assert "内网" in r.json()["detail"]

    def fail(url):
        raise extract.ExtractFailed("正文抽取失败", "自动抓取失败：被反爬拦截")

    monkeypatch.setattr(extract, "extract_article", fail)
    r = client.post("/documents/from-url", json={"url": "https://example.com/x"})
    assert r.status_code == 400
    assert "被反爬拦截" in r.json()["detail"]


def test_guess_url_title_falls_back_to_url_segment():
    from backend.main import _guess_url_title

    assert _guess_url_title("https://example.com/posts/rag-guide", "") == "rag-guide"
    assert _guess_url_title("https://example.com/", "") == "example.com"
