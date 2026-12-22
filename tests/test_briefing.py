"""AI 行业资讯简报（生成 / 兜底 / 保存知识库 / 接口）的测试。"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import briefing, database, hotspot
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _add_item(source_id, ext, title, minutes_ago=5, engagement=10):
    published = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    conn = database.get_connection()
    try:
        conn.execute(
            """
            INSERT INTO items (source_id, external_id, title, url, url_hash,
                               title_simhash, summary, published_at, engagement)
            VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)
            """,
            (source_id, ext, title, f"https://example.com/{ext}", f"hash-{ext}",
             str(hotspot.simhash(title)), published, engagement),
        )
        conn.commit()
    finally:
        conn.close()


def test_generate_briefing_uses_recent_hotspots_and_llm_summary(test_db, monkeypatch):
    _add_item("hn", "a1", "OpenAI 发布新模型")
    _add_item("github", "a2", "MCP 协议更新")
    _add_item("hn", "old", "很久以前的旧闻", minutes_ago=60 * 48)

    monkeypatch.setattr(
        briefing, "chat_with_llm",
        lambda prompt, **kwargs: '{"headline": "今日 AI：新模型与 MCP 更新", '
                                '"overview": "模型与协议都有更新。", '
                                '"key_points": ["新模型发布", "MCP 协议更新"]}',
    )
    result = briefing.generate_briefing(hours=24, limit=10, use_llm=True)

    assert result["llm"] is True
    assert result["headline"] == "今日 AI：新模型与 MCP 更新"
    assert result["item_count"] == 2
    assert len(result["items"]) == 2
    titles = [item["title"] for item in result["items"]]
    assert "OpenAI 发布新模型" in titles and "MCP 协议更新" in titles
    assert "很久以前的旧闻" not in titles

    markdown = result["markdown"]
    assert markdown.startswith("# 今日 AI：新模型与 MCP 更新")
    assert "## 摘要" in markdown and "模型与协议都有更新。" in markdown
    assert "## 要点" in markdown and "- MCP 协议更新" in markdown
    assert "OpenAI 发布新模型" in markdown
    assert "https://example.com/a1" in markdown


def test_generate_briefing_falls_back_when_llm_fails_or_invalid(test_db, monkeypatch):
    _add_item("hn", "b1", "RAG 新进展")
    _add_item("github", "b2", "Agent 框架发布")

    def boom(prompt, **kwargs):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(briefing, "chat_with_llm", boom)
    result = briefing.generate_briefing(hours=24, limit=10, use_llm=True)
    assert result["llm"] is False
    assert "AI 行业简报" in result["headline"]
    assert result["key_points"] and "RAG 新进展" in result["key_points"]
    assert "## 热点事件" in result["markdown"]

    # 模型返回非 JSON 也要退回规则摘要
    monkeypatch.setattr(briefing, "chat_with_llm", lambda prompt, **kwargs: "这不是 JSON")
    result2 = briefing.generate_briefing(hours=24, limit=10, use_llm=True)
    assert result2["llm"] is False
    assert "AI 行业简报" in result2["headline"]


def test_generate_briefing_without_items(test_db, monkeypatch):
    monkeypatch.setattr(briefing, "chat_with_llm",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应调模型")))
    result = briefing.generate_briefing(hours=24, limit=10, use_llm=True)
    assert result["item_count"] == 0
    assert result["items"] == []
    assert result["llm"] is False
    assert "没有采集到" in result["overview"]
    assert "过去窗口内没有采集到资讯" in result["markdown"]


def test_save_briefing_dedupes_and_stores_document(test_db, monkeypatch):
    _add_item("hn", "c1", "简报测试热点")
    monkeypatch.setattr(briefing, "chat_with_llm",
                        lambda prompt, **kwargs: '{"headline": "标题", "overview": "概述", "key_points": ["要点"]}')
    chunks_calls = []
    monkeypatch.setattr(briefing, "save_document_chunks",
                        lambda doc_id, text: chunks_calls.append((doc_id, text)) or 3)

    first = briefing.save_briefing(user_id=0, hours=24, use_llm=True)
    assert first["duplicate"] is False
    assert first["total_chunks"] == 3
    assert len(chunks_calls) == 1

    conn = database.get_connection()
    try:
        row = conn.execute(
            "SELECT title, content, summary, status, enrich, md5 FROM documents WHERE id = ?",
            (first["document_id"],),
        ).fetchone()
    finally:
        conn.close()
    assert row["title"].startswith("AI 行业简报 · ")
    assert "# 标题" in row["content"]
    assert row["summary"] == "概述"
    assert row["status"] == "active" and row["enrich"] == "done"
    assert row["md5"]

    second = briefing.save_briefing(user_id=0, hours=24, use_llm=True)
    assert second["duplicate"] is True
    assert second["document_id"] == first["document_id"]
    assert len(chunks_calls) == 1


def test_briefing_endpoints(client, monkeypatch):
    _add_item("hn", "d1", "接口测试热点")
    monkeypatch.setattr(briefing, "chat_with_llm",
                        lambda prompt, **kwargs: '{"headline": "接口标题", "overview": "接口概述", "key_points": ["接口要点"]}')
    monkeypatch.setattr(briefing, "save_document_chunks", lambda doc_id, text: 2)

    r = client.get("/briefing/daily?hours=24&limit=10")
    assert r.status_code == 200
    body = r.json()
    assert body["headline"] == "接口标题"
    assert body["items"][0]["title"] == "接口测试热点"

    assert client.get("/briefing/daily?hours=0").status_code == 400
    assert client.get("/briefing/daily?limit=99").status_code == 400

    saved = client.post("/briefing/save", json={"hours": 24, "limit": 10, "use_llm": True})
    assert saved.status_code == 200
    assert saved.json()["duplicate"] is False
    assert saved.json()["total_chunks"] == 2

    again = client.post("/briefing/save", json={"hours": 24, "limit": 10, "use_llm": True})
    assert again.json()["duplicate"] is True
    assert client.post("/briefing/save", json={"hours": 9999}).status_code == 400
