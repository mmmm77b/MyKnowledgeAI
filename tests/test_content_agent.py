"""内容匹配判定（content_judge）与主线端点 / MD5 去重的测试。"""

import hashlib
import io

import pytest
from fastapi.testclient import TestClient

from backend import content_judge
from backend.main import app


@pytest.fixture
def client(test_db, monkeypatch):
    # 上传会调 build_note（LLM）+ save_document_chunks（embedding）——测试里都用假的
    from backend import summarize
    from backend import main as main_mod
    monkeypatch.setattr(summarize, "build_note",
                        lambda title, text: {"tldr": "RAG 知识库", "domain": "RAG",
                                             "difficulty": "入门", "tags": ["RAG"],
                                             "points": [], "lecture": "", "problem": "",
                                             "scenario": ""})
    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    with TestClient(app) as c:
        yield c


# ---- 判定 ----

def test_judge_spam_skips():
    r = content_judge.judge("限时秒杀 全场一折广告", {"tldr": "优惠券领取"},
                            mainline="RAG 开发")
    assert r["verdict"] == "skip"


def test_judge_match_when_focus_overlaps():
    r = content_judge.judge("RAG 知识库搭建实战",
                            {"tldr": "讲检索增强生成", "domain": "RAG",
                             "tags": ["RAG", "知识库"]},
                            mainline="MyKnowledgeAI 个人知识库 RAG/Agent 开发")
    assert r["verdict"] == "match"
    assert r["recommend"]


def test_judge_pending_when_no_mainline():
    r = content_judge.judge("随便什么内容", {"tldr": "有效内容"}, mainline=None)
    assert r["verdict"] == "pending"


def test_judge_pending_when_not_matching():
    r = content_judge.judge("红烧肉做法", {"tldr": "家常菜教程", "domain": "美食"},
                            mainline="RAG 开发")
    assert r["verdict"] == "pending"


# ---- 主线端点 ----

def test_mainline_get_put_roundtrip(client):
    assert client.get("/profile/mainline").json()["mainline"] == ""
    r = client.put("/profile/mainline", json={"mainline": "RAG 开发 + 英语四级"})
    assert r.status_code == 200
    assert client.get("/profile/mainline").json()["mainline"] == "RAG 开发 + 英语四级"


# ---- MD5 去重 ----

def test_upload_deduplicates_by_md5(client):
    content = b"RAG is retrieval augmented generation. " * 20
    def upload(name):
        return client.post("/documents/upload",
                           files={"file": (name, io.BytesIO(content), "text/plain")})

    r1 = upload("a.txt")
    assert r1.status_code == 200
    r2 = upload("b.txt")   # 同样内容、不同文件名
    assert r2.status_code == 200
    assert r2.json().get("duplicate") is True


def test_document_status_patch(client):
    r = client.post("/documents/upload",
                    files={"file": ("s.txt", io.BytesIO(b"hello RAG world " * 30), "text/plain")})
    doc_id = r.json()["document_id"]
    assert client.patch(f"/documents/{doc_id}/status",
                        json={"status": "skipped"}).status_code == 200
    docs = client.get("/documents").json()["documents"]
    mine = [d for d in docs if d["id"] == doc_id][0]
    assert mine["status"] == "skipped"


# ---- 异步分析管线（ingest_pipeline）----

def test_upload_returns_pending_and_background_analyze_fills_note(client, monkeypatch):
    """上传立即返回 enrich=pending；后台分析完成后补上笔记 + 判定。"""
    import io
    from backend import ingest_pipeline
    # 不让上传真的起后台线程（否则和下面的同步调用抢 CAS，测试会随机失败）
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a, **k: None)
    r = client.post("/documents/upload",
                    files={"file": ("async.txt", io.BytesIO(b"RAG knowledge base " * 30), "text/plain")})
    assert r.status_code == 200
    body = r.json()
    assert body["enrich"] == "pending"
    doc_id = body["document_id"]

    # 模拟后台线程：直接同步跑一次分析
    ingest_pipeline.analyze_document(doc_id, "async", "RAG knowledge base " * 30, 0)

    s = client.get(f"/documents/{doc_id}/enrich").json()
    assert s["state"] == "done"
    doc = client.get(f"/documents/{doc_id}").json()
    assert doc["enrich"] == "done"
    assert doc["note"] is not None          # 笔记已生成
    assert doc["status"] in ("active", "pending", "skipped")


def test_enrich_status_unknown_document(client):
    assert client.get("/documents/999999/enrich").status_code == 404


def test_manual_status_patch_not_overwritten_by_background(client, monkeypatch):
    """用户手动改状态后，后台分析不再覆盖（竞态保护）。"""
    import io
    from backend import ingest_pipeline
    # 同样不让上传真起线程：这里要测的是「手动改完状态后 analyze_document 不会覆盖」
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a, **k: None)
    r = client.post("/documents/upload",
                    files={"file": ("race.txt", io.BytesIO(b"RAG race " * 30), "text/plain")})
    doc_id = r.json()["document_id"]
    # 用户抢先决定「跳过」
    assert client.patch(f"/documents/{doc_id}/status",
                        json={"status": "skipped"}).status_code == 200
    # 后台分析此时才跑 → 不应覆盖
    ingest_pipeline.analyze_document(doc_id, "race", "RAG race " * 30, 0)
    doc = client.get(f"/documents/{doc_id}").json()
    assert doc["status"] == "skipped"


def test_hotspot_ingest_uses_async_pipeline(test_db, monkeypatch):
    """热点收录也走同一套异步管线（不直接同步 build_note）。"""
    from backend import hotspot
    import sqlite3

    # 造一条热点 item
    conn = sqlite3.connect(str(test_db.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute(
        "INSERT INTO items (source_id, external_id, title, url, url_hash, summary, published_at, title_simhash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ("test", "ext-1", "RAG 热点文章", "http://example.com/a", "hash-1", "RAG 检索增强",
         "2026-12-20T00:00:00", 1),
    )
    conn.commit()
    item_id = conn.execute("SELECT id FROM items ORDER BY id DESC LIMIT 1").fetchone()[0]
    conn.close()

    monkeypatch.setattr(hotspot, "save_document_chunks",
                        lambda doc_id, text: 1, raising=False)
    # hotspot.ingest_item 内部 import chunk_service.save_document_chunks → mock 那个模块
    from backend import chunk_service
    monkeypatch.setattr(chunk_service, "save_document_chunks", lambda doc_id, text: 1)

    started = {}
    from backend import ingest_pipeline
    monkeypatch.setattr(ingest_pipeline, "start_analyze",
                        lambda doc_id, title, text, uid: started.update(
                            {"doc_id": doc_id, "title": title}))

    out = hotspot.ingest_item(item_id, manual_text="RAG 正文内容 " * 30, user_id=0)
    assert out["document_id"]
    assert out["note"] is None            # 笔记不在同步路径生成
    assert started["doc_id"] == out["document_id"]   # 后台管线被触发


def test_video_ingest_uses_async_pipeline(client, monkeypatch):
    """视频收录也走同一套异步管线（不阻塞返回）。"""
    from backend import video_source, ingest_pipeline, main as main_mod
    monkeypatch.setattr(video_source, "fetch_subtitles",
                        lambda url: {"title": "RAG 视频", "text": "RAG 视频字幕内容 " * 30,
                                     "language": "zh"})
    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    started = {}
    monkeypatch.setattr(ingest_pipeline, "start_analyze",
                        lambda doc_id, title, text, uid: started.update({"doc_id": doc_id}))
    r = client.post("/videos/ingest", json={"url": "https://example.com/v"})
    assert r.status_code == 200
    body = r.json()
    assert body["note"] is False           # 笔记后台生成
    assert started["doc_id"] == body["document_id"]
