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
