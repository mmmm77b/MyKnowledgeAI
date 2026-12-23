"""文件文本抽取（.txt / .pdf / .docx）的测试。"""

import io
import sys
import pytest

from backend import doc_parse


def _make_docx_bytes(text):
    """用 python-docx 造一个最小 docx。"""
    import docx

    d = docx.Document()
    for line in text.split("\n"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _make_pdf_bytes(text):
    """手工构造一个最小 PDF（Helvetica 字体，一页）。

    这是一个"能读"的最小 PDF —— 对象简单，xmp 不需要。
    """
    # 用 pypdf 的 writer 造空白页然后拼 content stream 比较复杂；
    # 直接手写一个最小 PDF（参考 PDF 1.4 规范）。
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1", errors="replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, xref_pos)
    return bytes(out)


def _make_multipage_pdf_bytes(texts):
    """用 pypdf 把多个单页 PDF 合并成多页 PDF。"""
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for text in texts:
        reader = PdfReader(io.BytesIO(_make_pdf_bytes(text)))
        for page in reader.pages:
            writer.add_page(page)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_extract_txt():
    out = doc_parse.extract_text("a.txt", "你好 AI".encode("utf-8"))
    assert out == "你好 AI"


def test_extract_txt_gbk_fallback():
    """GBK/GB18030 中文 txt 也能读（常见中文下载文本）。"""
    data = "中文 GBK 编码测试".encode("gbk")
    assert doc_parse.extract_text("a.txt", data) == "中文 GBK 编码测试"


def test_extract_md_is_text():
    out = doc_parse.extract_text("a.md", b"# title\nbody")
    assert "title" in out


def test_extract_docx():
    data = _make_docx_bytes("第一段\n第二段")
    out = doc_parse.extract_text("a.docx", data)
    assert "第一段" in out
    assert "第二段" in out


def test_extract_pdf():
    data = _make_pdf_bytes("Hello PDF")
    out = doc_parse.extract_text("a.pdf", data)
    assert "Hello PDF" in out


def test_unsupported_ext_raises():
    with pytest.raises(ValueError):
        doc_parse.extract_text("a.exe", b"xxx")


def test_txt_must_be_utf8():
    with pytest.raises(ValueError):
        doc_parse.extract_text("a.txt", b"\xff\xfe\x00bad")


def test_max_pdf_pages_env(monkeypatch):
    monkeypatch.delenv("MKAI_MAX_PDF_PAGES", raising=False)
    assert doc_parse._max_pdf_pages() == 200
    monkeypatch.setenv("MKAI_MAX_PDF_PAGES", "0")
    assert doc_parse._max_pdf_pages() == 200
    monkeypatch.setenv("MKAI_MAX_PDF_PAGES", "abc")
    assert doc_parse._max_pdf_pages() == 200
    monkeypatch.setenv("MKAI_MAX_PDF_PAGES", "5")
    assert doc_parse._max_pdf_pages() == 5


def test_extract_pdf_limits_pages(monkeypatch):
    data = _make_multipage_pdf_bytes(["PAGE ONE", "PAGE TWO", "PAGE THREE"])
    monkeypatch.setattr(doc_parse, "_extract_pdf_tables", lambda data: "")
    monkeypatch.setenv("MKAI_MAX_PDF_PAGES", "2")
    out = doc_parse.extract_text("a.pdf", data)
    assert "PAGE ONE" in out
    assert "PAGE TWO" in out
    assert "PAGE THREE" not in out
    assert "【文档共 3 页，仅解析前 2 页】" in out


def test_extract_pdf_under_limit_has_no_note(monkeypatch):
    data = _make_multipage_pdf_bytes(["PAGE ONE", "PAGE TWO"])
    monkeypatch.setattr(doc_parse, "_extract_pdf_tables", lambda data: "")
    out = doc_parse.extract_text("a.pdf", data)
    assert "PAGE ONE" in out and "PAGE TWO" in out
    assert "仅解析前" not in out


def _fake_mixed_ocr(monkeypatch, calls):
    def fake_ocr(data, warnings=None, stats=None, pages=None):
        calls.append(list(pages or []))
        if stats is not None:
            stats["ocr"] = True
        return "\n\n".join(f"OCR-PAGE-{p}" for p in (pages or []))

    monkeypatch.setattr(doc_parse, "_ocr_pdf", fake_ocr)
    monkeypatch.setattr(doc_parse, "_extract_pdf_tables", lambda data: "")


def test_mixed_pdf_ocr_only_missing_pages(monkeypatch):
    first = "Page one contains enough Latin characters to be treated as text."
    third = "Page three also has plenty of readable text for extraction."
    data = _make_multipage_pdf_bytes([first, "", third])
    calls = []
    _fake_mixed_ocr(monkeypatch, calls)

    text, meta = doc_parse.extract_text_with_meta("mixed.pdf", data)

    assert calls == [[2]]          # 只 OCR 空白缺文本的第 2 页
    assert "OCR-PAGE-2" in text
    assert text.index("Page one") < text.index("OCR-PAGE-2") < text.index("Page three")
    assert meta["ocr"] is True
    assert meta["pages"] == 3
    assert not any("缺少文本" in w for w in meta["warnings"])


def test_mixed_pdf_ocr_respects_max_ocr_pages(monkeypatch):
    first = "Page one contains enough Latin characters to be treated as text."
    fourth = "Page four also has plenty of readable text for extraction."
    data = _make_multipage_pdf_bytes([first, "", "", fourth])
    calls = []
    _fake_mixed_ocr(monkeypatch, calls)
    monkeypatch.setenv("MKAI_MAX_OCR_PAGES", "1")

    text, meta = doc_parse.extract_text_with_meta("mixed.pdf", data)

    assert calls == [[2]]          # 缺文本页 2/3 只 OCR 前 1 页
    assert "OCR-PAGE-2" in text
    assert "OCR-PAGE-3" not in text
    assert "【共 2 页缺少文本，仅 OCR 前 1 页】" in text
    assert any("MKAI_MAX_OCR_PAGES" in w for w in meta["warnings"])
    assert meta["ocr"] is True


def test_pdf_short_text_page_is_ocr_replaced(monkeypatch):
    second = "Page two contains enough Latin characters to be treated as text."
    data = _make_multipage_pdf_bytes(["Title", second])
    calls = []
    _fake_mixed_ocr(monkeypatch, calls)

    text, meta = doc_parse.extract_text_with_meta("short.pdf", data)

    assert calls == [[1]]          # 有效字符少于阈值的第 1 页会补 OCR
    assert "OCR-PAGE-1" in text
    assert "Title" not in text
    assert "Page two" in text
    assert meta["ocr"] is True


def test_ocr_pdf_only_requested_pages(monkeypatch):
    calls = []

    class _FakePage:
        def __init__(self, marker):
            self.marker = marker

        def to_image(self, **kwargs):
            return type("Img", (), {"original": self.marker})()

    class _FakePdf:
        pages = [_FakePage("P1"), _FakePage("P2"), _FakePage("P3")]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakePdfplumber:
        @staticmethod
        def open(_data):
            return _FakePdf()

    class _FakeTess:
        @staticmethod
        def image_to_string(img):
            calls.append(img)
            return f"ocr-{img}"

    monkeypatch.setitem(sys.modules, "pdfplumber", _FakePdfplumber)
    monkeypatch.setitem(sys.modules, "pytesseract", _FakeTess)

    out = doc_parse._ocr_pdf(b"fake", pages=[1, 3])

    assert calls == ["P1", "P3"]
    assert "ocr-P1" in out and "ocr-P3" in out and "ocr-P2" not in out
    assert "仅 OCR 前" not in out


def test_ocr_pdf_limits_pages(monkeypatch):
    calls = []

    class _FakePage:
        def to_image(self, **kwargs):
            return type("Img", (), {"original": object()})()

    class _FakePdf:
        pages = [_FakePage() for _ in range(4)]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakePdfplumber:
        @staticmethod
        def open(_data):
            return _FakePdf()

    class _FakeTess:
        @staticmethod
        def image_to_string(img):
            calls.append(img)
            return f"ocr-{len(calls)}"

    monkeypatch.setitem(sys.modules, "pdfplumber", _FakePdfplumber)
    monkeypatch.setitem(sys.modules, "pytesseract", _FakeTess)
    monkeypatch.setenv("MKAI_MAX_OCR_PAGES", "2")
    out = doc_parse._ocr_pdf(b"fake")
    assert len(calls) == 2
    assert "ocr-1" in out and "ocr-2" in out
    assert "ocr-3" not in out
    assert "【文档共 4 页，仅 OCR 前 2 页】" in out
