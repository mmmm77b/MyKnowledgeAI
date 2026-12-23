"""收录前相似去重：标题 n-gram/Jaccard、阈值配置、用户隔离与两个收录入口（from-url / hotspot）。"""

import pytest
from fastapi.testclient import TestClient

from backend import dedupe, hotspot
from backend.database import get_connection
from backend.main import app


def test_title_similarity_and_ngrams():
    assert dedupe.title_ngrams("") == set()
    assert dedupe.title_similarity("", "任意") == 0.0
    assert dedupe.title_similarity("OpenAI 发布 GPT-5 模型！", "openai发布gpt-5模型") == 1.0
    assert dedupe.title_similarity("红烧肉的家常做法", "RAG 检索增强生成入门") < 0.2
    mid = dedupe.title_similarity("RAG 入门教程", "RAG 入门教程 2026 更新版")
    assert 0.4 < mid < 0.95


def test_dedupe_threshold_and_days_env(monkeypatch):
    monkeypatch.delenv("MKAI_TITLE_DEDUP_THRESHOLD", raising=False)
    monkeypatch.delenv("MKAI_TITLE_DEDUP_DAYS", raising=False)
    assert dedupe.dedupe_threshold() == dedupe.DEFAULT_TITLE_THRESHOLD
    assert dedupe.dedupe_days() == dedupe.DEFAULT_RECENT_DAYS
    monkeypatch.setenv("MKAI_TITLE_DEDUP_THRESHOLD", "0.6")
    monkeypatch.setenv("MKAI_TITLE_DEDUP_DAYS", "7")
    assert dedupe.dedupe_threshold() == 0.6
    assert dedupe.dedupe_days() == 7
    for bad in ("0", "-1", "1.5", "abc", ""):
        monkeypatch.setenv("MKAI_TITLE_DEDUP_THRESHOLD", bad)
        assert dedupe.dedupe_threshold() == dedupe.DEFAULT_TITLE_THRESHOLD
    for bad in ("-3", "abc", ""):
        monkeypatch.setenv("MKAI_TITLE_DEDUP_DAYS", bad)
        assert dedupe.dedupe_days() == dedupe.DEFAULT_RECENT_DAYS


def _insert_doc(conn, title, user_id=0, status="active", created_at=None):
    sql = ("INSERT INTO documents (filename, content, user_id, title, status, created_at) "
           "VALUES (?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))")
    cur = conn.execute(sql, (title + ".md", "content", user_id, title, status, created_at))
    return cur.lastrowid


def test_find_similar_document_isolation_threshold_days_and_skipped(test_db, monkeypatch):
    monkeypatch.delenv("MKAI_TITLE_DEDUP_THRESHOLD", raising=False)
    monkeypatch.delenv("MKAI_TITLE_DEDUP_DAYS", raising=False)
    conn = get_connection()
    try:
        mine = _insert_doc(conn, "RAG 入门教程", user_id=0)
        skipped = _insert_doc(conn, "RAG 入门教程", user_id=0, status="skipped")
        other = _insert_doc(conn, "RAG 入门教程", user_id=2)
        partial = _insert_doc(conn, "RAG 入门教程 2026 更新版", user_id=9)
        old = _insert_doc(conn, "RAG 入门教程 2026 更新版", user_id=8,
                          created_at="2020-01-01 00:00:00")
        conn.commit()
    finally:
        conn.close()

    # 本人精确匹配（忽略标点/空格），分给 user 0；不返回 user 2 的文档
    hit = dedupe.find_similar_document(0, "rag入门教程！")
    assert hit["document_id"] == mine and hit["similarity"] >= 0.99
    hit_other = dedupe.find_similar_document(2, "RAG 入门教程")
    assert hit_other["document_id"] == other

    # skipped 文档被忽略；只有 skipped 相似稿时不命中
    assert dedupe.find_similar_document(0, "RAG入门教程", threshold=0.9)["document_id"] == mine
    conn = get_connection()
    try:
        conn.execute("DELETE FROM documents WHERE id = ?", (mine,))
        conn.commit()
    finally:
        conn.close()
    assert dedupe.find_similar_document(0, "RAG入门教程") is None

    # 阈值可调：低阈值命中 partial；高阈值不命中
    low = dedupe.find_similar_document(9, "RAG 入门教程", threshold=0.4, days=0)
    assert low["document_id"] == partial and low["similarity"] < 1.0
    assert dedupe.find_similar_document(9, "RAG 入门教程", threshold=0.99, days=0) is None

    # 时间窗口：默认 30 天排除 2020 年的旧文档；days=0 不限时间可命中
    assert dedupe.find_similar_document(8, "RAG 入门教程", threshold=0.4) is None
    old_hit = dedupe.find_similar_document(8, "RAG 入门教程", threshold=0.4, days=0)
    assert old_hit["document_id"] == old


@pytest.fixture
def client(test_db, monkeypatch):
    from backend import ingest_pipeline, main as main_mod

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a, **k: None)
    monkeypatch.delenv("MKAI_TITLE_DEDUP_THRESHOLD", raising=False)
    monkeypatch.delenv("MKAI_TITLE_DEDUP_DAYS", raising=False)
    with TestClient(app) as c:
        yield c


def test_from_url_dedupes_similar_title_and_returns_original_doc(client, monkeypatch):
    from backend import extract

    monkeypatch.setattr(extract, "extract_article",
                        lambda url: ("正文内容甲 " * 30, "local"))
    first = client.post("/documents/from-url", json={
        "url": "https://example.com/a",
        "title": "RAG 入门教程",
    }).json()
    assert first["document_id"] > 0 and not first.get("duplicate")

    # 不同 URL、不同正文 md5，但标题相似 → 返回原文档 id
    monkeypatch.setattr(extract, "extract_article",
                        lambda url: ("另一篇不同报道正文 " * 30, "local"))
    second = client.post("/documents/from-url", json={
        "url": "https://example.com/b",
        "title": "RAG入门教程！",
    })
    assert second.status_code == 200
    data = second.json()
    assert data["duplicate"] is True and data.get("similar") is True
    assert data["document_id"] == first["document_id"]
    assert data["title"] == "RAG 入门教程"
    assert data["similarity"] >= 0.99
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"] == 1
    finally:
        conn.close()

    # 不相似的标题正常入库
    third = client.post("/documents/from-url", json={
        "url": "https://example.com/c",
        "title": "红烧肉的家常做法",
    }).json()
    assert not third.get("duplicate") and third["document_id"] != first["document_id"]
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"] == 2
    finally:
        conn.close()


def test_hotspot_ingest_similar_title_skips_and_marks_item(test_db, monkeypatch):
    monkeypatch.delenv("MKAI_TITLE_DEDUP_THRESHOLD", raising=False)
    monkeypatch.delenv("MKAI_TITLE_DEDUP_DAYS", raising=False)
    conn = get_connection()
    try:
        doc_id = _insert_doc(conn, "量子位：新品发布速览", user_id=0)
        cur = conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, published_at) "
            "VALUES ('hn', 'e1', ?, 'https://example.com/other', 'h1', '2026-01-01')",
            ("量子位 新品发布速览！",),
        )
        item_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    result = hotspot.ingest_item(item_id, manual_text="正文内容 " * 30, user_id=0)
    assert result["duplicate"] is True
    assert result["document_id"] == doc_id
    assert result["title"] == "量子位：新品发布速览"
    assert result["chunks"] == 0 and result["extract_backend"] == "duplicate"
    assert result["similarity"] >= 0.99
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"] == 1
        row = conn.execute("SELECT document_id FROM items WHERE id = ?", (item_id,)).fetchone()
    finally:
        conn.close()
    assert row["document_id"] == doc_id
