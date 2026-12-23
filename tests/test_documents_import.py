"""知识库导出 JSON 导入恢复 POST /documents/import 的测试（字段保留 / md5 去重 / 校验上限 / 离线缺失向量）。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend.database import get_connection
from backend.main import MAX_IMPORT_DOCUMENTS, app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _docs():
    return [
        {
            "id": 1,
            "filename": "rag.md",
            "title": "RAG 入门",
            "source_url": "https://example.com/rag",
            "summary": json.dumps({"tldr": "旧摘要", "tags": ["RAG", "检索"]}, ensure_ascii=False),
            "content": "检索增强生成的第一段内容",
            "status": "active",
        },
        {   # 与第 1 篇内容相同 → 批内去重跳过
            "id": 2,
            "filename": "dup.md",
            "title": "重复",
            "content": "检索增强生成的第一段内容",
        },
        {   # 顶层 tags 且 summarized 为空，状态 skipped 保留
            "id": 3,
            "filename": "notes.md",
            "title": "工作笔记",
            "content": "另一篇独立的正文内容",
            "tags": [" 周会 ", "周会", "行动项"],
            "status": "skipped",
        },
    ]


def test_import_restores_fields_and_dedupes(client, monkeypatch):
    from backend import main as main_mod

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 2)
    # 库里已有同内容文档 → 跳过
    import hashlib
    existing_md5 = hashlib.md5("已有正文内容".encode("utf-8")).hexdigest()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO documents (filename, content, title, user_id, md5, status) "
            "VALUES ('old.md', '已有正文内容', '旧文档', 0, ?, 'active')",
            (existing_md5,),
        )
        conn.commit()
    finally:
        conn.close()

    payload = {"version": 1, "exported_at": "2026-01-01T00:00:00+00:00", "documents": _docs() + [
        {"title": "旧内容", "content": "已有正文内容"},
    ]}
    r = client.post("/documents/import", json=payload)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data == {"ok": True, "imported": 2, "skipped": 2, "failed": 0}

    conn = get_connection()
    try:
        rows = {r["title"]: r for r in conn.execute(
            "SELECT title, filename, source_url, summary, status, md5, enrich, user_id "
            "FROM documents WHERE title != '旧文档'").fetchall()}
    finally:
        conn.close()
    assert set(rows) == {"RAG 入门", "工作笔记"}
    rag = rows["RAG 入门"]
    assert rag["filename"] == "rag.md"
    assert rag["source_url"] == "https://example.com/rag"
    assert rag["status"] == "active" and rag["enrich"] == "done"
    note = json.loads(rag["summary"])
    assert note["tldr"] == "旧摘要" and note["tags"] == ["RAG", "检索"]
    note2 = json.loads(rows["工作笔记"]["summary"])
    assert note2["tags"] == ["周会", "行动项"]
    assert rows["工作笔记"]["status"] == "skipped"
    assert rag["md5"] and rag["user_id"] == 0

    # 再次导入相同内容 → 全部跳过
    r2 = client.post("/documents/import", json={"documents": _docs()})
    assert r2.status_code == 200
    assert r2.json() == {"ok": True, "imported": 0, "skipped": 3, "failed": 0}


def test_import_validation_and_limit(client, monkeypatch):
    from backend import main as main_mod

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    # 缺少 documents 列表 / 类型不对
    for bad in ({}, {"documents": "x"}, {"documents": None}):
        r = client.post("/documents/import", json=bad)
        assert r.status_code == 400
        assert "缺少 documents 列表" in r.json()["detail"]
    # 超过上限
    too_many = [{"title": f"t{i}", "content": f"content-{i}"} for i in range(MAX_IMPORT_DOCUMENTS + 1)]
    r = client.post("/documents/import", json={"documents": too_many})
    assert r.status_code == 400
    assert "最多导入" in r.json()["detail"]
    # 空列表：200 且全为 0
    r = client.post("/documents/import", json={"documents": []})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "imported": 0, "skipped": 0, "failed": 0}
    # 结构不合法的条目计入 failed，不影响合法条目
    r = client.post("/documents/import", json={"documents": [
        "not-a-dict",
        {"title": "空内容", "content": "   "},
        {"title": "", "content": "合法的一篇正文"},
    ]})
    assert r.status_code == 200
    data = r.json()
    assert data["imported"] == 1 and data["failed"] == 2 and data["skipped"] == 0
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT title, filename FROM documents WHERE content = '合法的一篇正文'").fetchone()
    finally:
        conn.close()
    assert row["title"] == "导入文档" and row["filename"] == "导入文档.md"


def test_import_vector_failure_marks_missing_without_blocking(client, monkeypatch):
    from backend import chunk_service

    def boom(texts):
        raise RuntimeError("ollama offline")

    monkeypatch.setattr(chunk_service, "get_embeddings", boom)
    r = client.post("/documents/import", json={"documents": [
        {"title": "离线文档", "content": "离线状态导入的正文，需要切成片段。"},
    ]})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "imported": 1, "skipped": 0, "failed": 0}
    conn = get_connection()
    try:
        doc = conn.execute(
            "SELECT id FROM documents WHERE title = '离线文档'").fetchone()
        rows = conn.execute(
            "SELECT vector_status, embedding FROM chunks WHERE document_id = ?",
            (doc["id"],)).fetchall()
    finally:
        conn.close()
    assert rows and all(row["vector_status"] == "missing" for row in rows)
    assert all(row["embedding"] is None for row in rows)

    # save_document_chunks 整体抛错时也不阻断导入，并尽力把片段标 missing
    from backend import main as main_mod

    def crash(doc_id, text):
        raise RuntimeError("chunk crash")

    monkeypatch.setattr(main_mod, "save_document_chunks", crash)
    r2 = client.post("/documents/import", json={"documents": [
        {"title": "切片异常文档", "content": "切片抛错的正文内容。"},
    ]})
    assert r2.status_code == 200, r2.text
    assert r2.json()["imported"] == 1 and r2.json()["failed"] == 0
    conn = get_connection()
    try:
        exists = conn.execute(
            "SELECT COUNT(*) c FROM documents WHERE title = '切片异常文档'").fetchone()["c"]
    finally:
        conn.close()
    assert exists == 1


def test_import_restores_space_parse_meta_created_at_and_fallbacks(client, monkeypatch):
    from backend import main as main_mod, spaces

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    mine = spaces.create_space("导入空间", user_id=0)
    others = spaces.create_space("别人的空间", user_id=99)
    meta = {
        "format": "pdf", "pages": 3, "ocr": True, "tables": 2,
        "warnings": ["第 2 页文本抽取失败"], "chars": 120,
    }
    r = client.post("/documents/import", json={"documents": [
        {
            "title": "带元数据",
            "content": "带元数据的导入正文",
            "status": "skipped",
            "space_id": mine["id"],
            "parse_meta": meta,
            "created_at": "2026-01-02 03:04:05",
        },
        {
            "title": "非法字段",
            "content": "非法字段回退正文",
            "status": "weird",
            "space_id": others["id"],
            "parse_meta": "not-json",
            "created_at": "not-a-date",
        },
        {
            "title": "字符串元数据",
            "content": "字符串元数据正文",
            "space_id": 999999,
            "parse_meta": json.dumps(meta, ensure_ascii=False),
        },
    ]})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "imported": 3, "skipped": 0, "failed": 0}

    conn = get_connection()
    try:
        rows = {row["title"]: row for row in conn.execute(
            "SELECT title, status, space_id, parse_meta, created_at "
            "FROM documents WHERE user_id = 0").fetchall()}
    finally:
        conn.close()
    first = rows["带元数据"]
    assert first["status"] == "skipped"
    assert first["space_id"] == mine["id"]
    assert json.loads(first["parse_meta"]) == meta
    assert first["created_at"] == "2026-01-02 03:04:05"

    second = rows["非法字段"]
    assert second["status"] == "active"
    assert (second["space_id"] or 0) == 0      # 别人的空间不能导入，回退未分组
    assert second["parse_meta"] is None
    assert second["created_at"] and second["created_at"] != "not-a-date"

    third = rows["字符串元数据"]
    assert (third["space_id"] or 0) == 0
    assert json.loads(third["parse_meta"]) == meta
    assert third["created_at"]


def test_export_then_import_round_trip_preserves_document_fields(test_db, monkeypatch):
    from backend import export_data, main as main_mod, spaces
    from backend.database import get_connection

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    space = spaces.create_space("往返空间", user_id=0)
    meta = {
        "format": "pdf", "pages": 1, "ocr": False, "tables": 0,
        "warnings": [], "chars": 6,
    }
    note = {"tldr": "往返摘要", "tags": ["RAG", "导出"]}
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents "
            "(filename, content, title, source_url, summary, status, md5, "
            " space_id, parse_meta, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
            (
                "roundtrip.pdf", "往返导入正文", "往返文档",
                "https://example.com/roundtrip",
                json.dumps(note, ensure_ascii=False), "skipped",
                space["id"], json.dumps(meta, ensure_ascii=False),
                "2026-01-03 04:05:06",
            ),
        )
        doc_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    exported = export_data.export_json(user_id=0)
    exported_doc = next(d for d in exported["documents"] if d["title"] == "往返文档")
    assert exported_doc["status"] == "skipped"
    assert exported_doc["space_id"] == space["id"]
    assert json.loads(exported_doc["parse_meta"]) == meta
    assert exported_doc["created_at"] == "2026-01-03 04:05:06"

    # 删除原文档后仅靠导出 JSON 恢复
    conn = get_connection()
    try:
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.commit()
    finally:
        conn.close()

    with TestClient(app) as client:
        r = client.post("/documents/import", json=exported)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "imported": 1, "skipped": 0, "failed": 0}

    conn = get_connection()
    try:
        restored = conn.execute(
            "SELECT filename, title, source_url, summary, status, space_id, "
            "parse_meta, created_at FROM documents WHERE title = '往返文档'"
        ).fetchone()
    finally:
        conn.close()
    assert restored["filename"] == "roundtrip.pdf"
    assert restored["source_url"] == "https://example.com/roundtrip"
    assert json.loads(restored["summary"]) == note
    assert restored["status"] == "skipped"
    assert restored["space_id"] == space["id"]
    assert json.loads(restored["parse_meta"]) == meta
    assert restored["created_at"] == "2026-01-03 04:05:06"
