"""本地 .html/.htm 上传解析测试（标题/正文提取、script/style 剥离、编码回退、HTTP 上传）。"""

import io

import pytest
from fastapi.testclient import TestClient

from backend import doc_parse
from backend.database import get_connection
from backend.main import app


def test_extract_html_title_body_and_strip_script_style():
    html = """<!DOCTYPE html>
<html><head>
<title>  RAG 入门 &amp; 实践  </title>
<style>.x { color: red; } body { margin: 0; }</style>
<script>console.log("secret-script-token")</script>
</head>
<body>
  <h1>检索增强生成</h1>
  <p>第一段&nbsp;正文 &lt;RAG&gt;。</p>
  <noscript>请开启 JavaScript</noscript>
  <ul><li>要点 A</li><li>要点 B</li></ul>
</body></html>"""
    out = doc_parse.extract_text("article.html", html.encode("utf-8"))
    lines = out.splitlines()
    assert lines[0] == "RAG 入门 & 实践"
    assert "检索增强生成" in out
    assert "第一段 正文 <RAG>。" in out
    assert "要点 A" in out and "要点 B" in out
    assert "console.log" not in out
    assert "secret-script-token" not in out
    assert "color: red" not in out
    assert "请开启 JavaScript" not in out


def test_extract_htm_and_gbk_fallback():
    html = "<html><head><title>中文标题</title></head><body><p>中文正文</p></body></html>"
    out = doc_parse.extract_text("page.htm", html.encode("gb18030"))
    assert "中文标题" in out and "中文正文" in out
    assert ".html" in doc_parse.SUPPORTED_EXTS and ".htm" in doc_parse.SUPPORTED_EXTS


def test_extract_html_without_title_still_returns_body():
    out = doc_parse.extract_text("plain.html", b"<div>hello <b>world</b></div>")
    assert out == "hello world"


def test_upload_html_endpoint_parses_and_stores(test_db, monkeypatch):
    from backend import main as main_mod

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    monkeypatch.setattr("backend.summarize.build_note",
                        lambda title, text: {"tldr": "t", "points": [], "lecture": ""})
    html = ("<html><head><title>测试网页</title>"
            "<script>var hidden = 'nope';</script></head>"
            "<body><p>这是正文内容。</p></body></html>")
    with TestClient(app) as client:
        r = client.post(
            "/documents/upload",
            files={"file": ("local.html", io.BytesIO(html.encode("utf-8")), "text/html")},
        )
    assert r.status_code == 200, r.text
    doc_id = r.json()["document_id"]
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT content FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
    finally:
        conn.close()
    assert "测试网页" in row["content"]
    assert "这是正文内容。" in row["content"]
    assert "nope" not in row["content"]
