"""单会话导出 GET /sessions/{id}/export 测试：Markdown / JSON 内容与来源、归属隔离、格式校验。"""

import pytest
from fastapi.testclient import TestClient

from backend import session_store
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _seed_session(title="RAG 学习讨论", user_id=0):
    sid = session_store.create_session(title=title, user_id=user_id)
    session_store.add_message(sid, "user", "什么是 RAG？")
    session_store.add_message(
        sid, "assistant", "RAG 是检索增强生成。",
        sources=[
            {
                "content": "RAG 先检索相关片段再交给模型生成",
                "document_id": 7,
                "title": "检索增强生成 RAG 入门",
                "similarity": 0.9123,
            },
            {
                "content": "另一段引用",
                "document_id": 8,
                "filename": "rag-notes.md",
            },
        ],
    )
    session_store.add_message(sid, "user", "再详细一点")
    return sid


def test_export_session_markdown_includes_messages_and_sources(client):
    sid = _seed_session()
    r = client.get(f"/sessions/{sid}/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/markdown")
    assert f'session-{sid}.md' in r.headers.get("content-disposition", "")
    text = r.text
    assert "# 会话：RAG 学习讨论" in text
    assert "## 用户" in text and "什么是 RAG？" in text
    assert "## 助手" in text and "RAG 是检索增强生成。" in text
    assert "### 引用来源" in text
    assert "1. 检索增强生成 RAG 入门" in text
    assert "文档 ID 7" in text and "相似度 0.9123" in text
    assert "RAG 先检索相关片段再交给模型生成" in text
    assert "2. rag-notes.md" in text and "文档 ID 8" in text
    assert "再详细一点" in text

    r_md = client.get(f"/sessions/{sid}/export?format=md")
    assert r_md.status_code == 200
    assert "## 用户" in r_md.text


def test_export_session_json_structure(client):
    sid = _seed_session(title="聊天记录")
    r = client.get(f"/sessions/{sid}/export?format=json")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")
    assert f'session-{sid}.json' in r.headers.get("content-disposition", "")
    data = r.json()
    assert data["id"] == sid and data["title"] == "聊天记录"
    assert data["message_count"] == 3 and len(data["messages"]) == 3
    assert data["exported_at"]
    first, second, third = data["messages"]
    assert first == {"role": "user", "content": "什么是 RAG？", "sources": []}
    assert second["role"] == "assistant"
    assert second["content"] == "RAG 是检索增强生成。"
    assert len(second["sources"]) == 2
    assert second["sources"][0]["document_id"] == 7
    assert second["sources"][0]["title"] == "检索增强生成 RAG 入门"
    assert third["content"] == "再详细一点"


def test_export_session_only_owner_and_format_validation(client):
    mine = _seed_session(title="我的会话")
    other = session_store.create_session(title="别人的会话", user_id=99)
    session_store.add_message(other, "user", "秘密")
    # 非本人 / 不存在 → 404
    assert client.get(f"/sessions/{other}/export").status_code == 404
    assert client.get(f"/sessions/{other}/export?format=json").status_code == 404
    assert client.get("/sessions/999999/export").status_code == 404
    # 本人可导出（空标题会话回退「对话 #id」）
    empty = session_store.create_session(title="", user_id=0)
    r = client.get(f"/sessions/{empty}/export")
    assert r.status_code == 200
    assert f"# 会话：对话 {empty}" in r.text
    # 非法 format → 400
    bad = client.get(f"/sessions/{mine}/export?format=pdf")
    assert bad.status_code == 400
    assert "markdown 或 json" in bad.json()["detail"]
