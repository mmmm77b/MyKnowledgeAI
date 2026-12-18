"""文档解析深度：PDF 表格（pdfplumber）+ OCR 兜底的测试（不联网）。"""

import importlib.util
import pathlib

import pytest

from backend import doc_parse


def _load_make_pdf_bytes():
    p = pathlib.Path(__file__).parent / "test_doc_parse.py"
    spec = importlib.util.spec_from_file_location("test_doc_parse", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._make_pdf_bytes


def test_format_table():
    assert doc_parse._format_table([["a", "b"], ["1", "2"]]) == "a | b\n1 | 2"


def test_format_table_skips_empty_rows_and_newlines():
    assert doc_parse._format_table([["a\nx", "b"], ["", ""]]) == "a x | b"


def test_extract_pdf_includes_tables(monkeypatch):
    make_pdf = _load_make_pdf_bytes()
    monkeypatch.setattr(doc_parse, "_extract_pdf_tables",
                        lambda data: "col1 | col2\nv1 | v2")
    out = doc_parse.extract_text("a.pdf", make_pdf("hello"))
    assert "hello" in out
    assert "【表格】" in out
    assert "col1 | col2" in out


def test_extract_pdf_falls_back_to_ocr(monkeypatch):
    make_pdf = _load_make_pdf_bytes()
    monkeypatch.setattr(doc_parse, "_extract_pdf_tables", lambda data: "")
    monkeypatch.setattr(doc_parse, "_ocr_pdf", lambda data: "OCR 出来的文字")
    out = doc_parse.extract_text("scan.pdf", make_pdf(""))
    assert out == "OCR 出来的文字"


def test_supported_exts_include_images():
    assert ".png" in doc_parse.SUPPORTED_EXTS
    assert ".jpg" in doc_parse.SUPPORTED_EXTS


def test_extract_image_without_pytesseract_raises(monkeypatch):
    # 环境里没装 pytesseract（或 tesseract）时，要给人话而不是崩
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "pytesseract":
            raise ImportError("no pytesseract")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ValueError):
        doc_parse._extract_image(b"fake")
