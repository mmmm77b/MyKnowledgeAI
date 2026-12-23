"""解析元数据与异常不静默（documents.parse_meta / PDF 表格与 OCR warnings）测试。"""

import importlib.util
import io
import json
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

from backend import doc_parse
from backend.database import get_connection
from backend.main import app


def _load_make_pdf_bytes():
    p = pathlib.Path(__file__).parent / "test_doc_parse.py"
    spec = importlib.util.spec_from_file_location("test_doc_parse", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._make_pdf_bytes


def test_extract_text_with_meta_non_pdf():
    text, meta = doc_parse.extract_text_with_meta("a.txt", "你好".encode("utf-8"))
    assert text == "你好"
    assert meta == {
        "format": "txt", "pages": None, "ocr": False, "tables": 0,
        "warnings": [], "chars": 2,
    }
    out = doc_parse.extract_text("a.txt", "你好".encode("utf-8"))
    assert out == "你好"


def test_extract_text_with_meta_pdf_has_pages_and_warnings(monkeypatch):
    make_pdf = _load_make_pdf_bytes()

    def fake_tables(data, warnings=None, stats=None):
        if warnings is not None:
            warnings.append("PDF 表格抽取失败：RuntimeError")
        return ""

    monkeypatch.setattr(doc_parse, "_extract_pdf_tables", fake_tables)
    text, meta = doc_parse.extract_text_with_meta("doc.pdf", make_pdf("Hello PDF"))
    assert "Hello PDF" in text
    assert meta["format"] == "pdf"
    assert meta["pages"] == 1
    assert meta["ocr"] is False
    assert meta["tables"] == 0
    assert "chars" in meta and meta["chars"] == len(text)
    assert any("PDF 表格抽取失败" in w for w in meta["warnings"])


def test_pdf_table_failure_and_ocr_failure_write_warnings(monkeypatch):
    warnings = []

    class BrokenPdfplumber:
        @staticmethod
        def open(_data):
            raise RuntimeError("broken pdfplumber")

    monkeypatch.setitem(sys.modules, "pdfplumber", BrokenPdfplumber)
    monkeypatch.setitem(sys.modules, "pytesseract", object())
    assert doc_parse._extract_pdf_tables(b"x", warnings) == ""
    assert any("PDF 表格抽取失败：RuntimeError" in w for w in warnings)
    warnings2 = []
    assert doc_parse._ocr_pdf(b"x", warnings2) == ""
    assert any("PDF OCR 失败：RuntimeError" in w for w in warnings2)


def test_extract_text_with_meta_ocr_warning_flow(monkeypatch):
    make_pdf = _load_make_pdf_bytes()
    monkeypatch.setattr(doc_parse, "_extract_pdf_tables",
                        lambda data, warnings=None, stats=None: "")

    def fake_ocr(data, warnings=None, stats=None):
        if warnings is not None:
            warnings.append("PDF OCR 失败：RuntimeError")
        return ""

    monkeypatch.setattr(doc_parse, "_ocr_pdf", fake_ocr)
    text, meta = doc_parse.extract_text_with_meta("scan.pdf", make_pdf(""))
    assert text == ""
    assert meta["pages"] == 1 and meta["ocr"] is False
    assert any("PDF OCR 失败" in w for w in meta["warnings"])


def test_migration_v29_adds_parse_meta_column(test_db):
    assert test_db.get_schema_version() >= 29
    conn = get_connection()
    try:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(documents)").fetchall()]
    finally:
        conn.close()
    assert "parse_meta" in cols


def test_upload_pdf_persists_parse_meta_and_detail_returns_it(test_db, monkeypatch):
    from backend import ingest_pipeline
    from backend import main as main_mod

    monkeypatch.setattr(main_mod, "save_document_chunks", lambda doc_id, text: 1)
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a, **k: None)

    def fake_tables(data, warnings=None, stats=None):
        if warnings is not None:
            warnings.append("PDF 表格抽取失败：ValueError")
        return ""

    monkeypatch.setattr(doc_parse, "_extract_pdf_tables", fake_tables)
    make_pdf = _load_make_pdf_bytes()
    with TestClient(app) as client:
        r = client.post(
            "/documents/upload",
            files={"file": ("bad.pdf", io.BytesIO(make_pdf("Hello PDF")), "application/pdf")},
        )
        assert r.status_code == 200, r.text
        data = r.json()
        doc_id = data["document_id"]
        meta = data["parse_meta"]
        assert meta["format"] == "pdf" and meta["pages"] == 1
        assert any("PDF 表格抽取失败" in w for w in meta["warnings"])

        detail = client.get(f"/documents/{doc_id}").json()
        assert detail["parse_meta"]["warnings"] == meta["warnings"]
        assert detail["parse_meta"]["pages"] == 1

    conn = get_connection()
    try:
        raw = conn.execute(
            "SELECT parse_meta FROM documents WHERE id = ?", (doc_id,)).fetchone()["parse_meta"]
    finally:
        conn.close()
    stored = json.loads(raw)
    assert stored["format"] == "pdf" and stored["warnings"]
