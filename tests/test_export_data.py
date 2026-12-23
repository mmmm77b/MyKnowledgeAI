"""数据导出（JSON / Markdown）的测试。"""

import json

from backend import export_data


def _seed(test_db):
    from backend.database import get_connection

    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO documents (filename, content, title, source_url, summary) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "doc.txt",
                "这是正文内容",
                "测试文档",
                "https://example.com/a",
                json.dumps({"tldr": "一句话摘要", "points": ["点1"], "lecture": "讲解"}),
            ),
        )
        conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, published_at) "
            "VALUES ('s1', 'e1', '条目1', 'https://example.com/1', 'h1', '2026-01-01T00:00:00+00:00')"
        )
        conn.commit()
    finally:
        conn.close()


def test_export_json_shape(test_db):
    _seed(test_db)

    data = export_data.export_json()

    assert data["version"] == 1
    assert "exported_at" in data
    for key in ("documents", "items", "sources", "scheduler_state", "sessions", "messages"):
        assert key in data
    assert len(data["documents"]) == 1
    assert data["documents"][0]["title"] == "测试文档"
    assert len(data["items"]) == 1


def test_export_markdown_contains_title_and_body(test_db):
    _seed(test_db)

    md = export_data.export_markdown()

    assert isinstance(md, str)
    assert "测试文档" in md
    assert "这是正文内容" in md
    assert "一句话摘要" in md


def test_export_json_is_serializable(test_db):
    _seed(test_db)
    text = json.dumps(export_data.export_json(), ensure_ascii=False)
    assert "测试文档" in text


def test_export_json_includes_status_space_parse_meta_and_created_at(test_db):
    from backend import spaces
    from backend.database import get_connection

    space = spaces.create_space("导出空间", user_id=0)
    meta = {
        "format": "pdf", "pages": 2, "ocr": True, "tables": 1,
        "warnings": ["第 2 页文本抽取失败"], "chars": 88,
    }
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO documents "
            "(filename, content, title, status, space_id, parse_meta, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "scan.pdf", "带解析元数据的正文", "扫描文档", "skipped",
                space["id"], json.dumps(meta, ensure_ascii=False),
                "2026-01-02 03:04:05",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    data = export_data.export_json(user_id=0)
    doc = next(d for d in data["documents"] if d["title"] == "扫描文档")
    assert doc["status"] == "skipped"
    assert doc["space_id"] == space["id"]
    assert doc["created_at"] == "2026-01-02 03:04:05"
    assert json.loads(doc["parse_meta"]) == meta
