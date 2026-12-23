"""上传文件的文本抽取：.txt / .md / .pdf / .docx / .srt / .vtt / .html / .htm -> 纯文本。

PDF 用 pypdf，docx 用 python-docx（都是纯 Python，没系统依赖）。
字幕 (.srt/.vtt) 转成带时间戳的文本（见 video_source）。
本地 HTML 用标准库 html.parser 抽 <title> 与正文，跳过 script/style 等。
"""

import os
import re
from pathlib import Path

SUPPORTED_EXTS = (
    ".txt", ".pdf", ".docx", ".md", ".srt", ".vtt", ".html", ".htm",
    ".png", ".jpg", ".jpeg",
)


def _env_positive_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _max_pdf_pages() -> int:
    """单个 PDF 最多解析多少页（环境变量 MKAI_MAX_PDF_PAGES，默认 200）。"""
    return _env_positive_int("MKAI_MAX_PDF_PAGES", 200)


def _max_ocr_pages() -> int:
    """扫描版 PDF 最多 OCR 多少页（环境变量 MKAI_MAX_OCR_PAGES，默认 20）。"""
    return _env_positive_int("MKAI_MAX_OCR_PAGES", 20)


# 单页有效字符数低于该值视为「缺文本页」（扫描页/纯图片页），混合 PDF 只 OCR 这些页
OCR_MIN_PAGE_CHARS = 20


def _extract_subtitle(data: bytes) -> str:
    """字幕文件 -> 带时间戳的文本。"""
    from backend.video_source import parse_subtitle_text, subtitle_to_text

    text = data.decode("utf-8", errors="replace")
    entries = parse_subtitle_text(text)
    if not entries:
        return text
    return subtitle_to_text(entries)


def _extract_txt(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("gb18030")   # 常见中文 txt 是 GBK/GB18030
        except UnicodeDecodeError:
            raise ValueError("文件编码必须为 UTF-8 或 GBK/GB18030")


def _extract_html(data: bytes) -> str:
    """本地 .html/.htm → 纯文本：优先 <title> 作为首行，正文按块分行并压缩空白。

    解析器统一用 feeds._TextExtractor（feeds.html_to_text 与上传 HTML 共用一份）。
    """
    try:
        raw_html = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw_html = data.decode("gb18030")
        except UnicodeDecodeError:
            raise ValueError("HTML 文件编码必须为 UTF-8 或 GBK/GB18030")
    from backend.feeds import html_to_document_text
    return html_to_document_text(raw_html)


def _format_table(table):
    """把 pdfplumber 的 table（二维 list）转成一行行 "a | b | c" 的文本。"""
    lines = []
    for row in table or []:
        cells = [(c or "").replace("\n", " ").strip() for c in row]
        if any(cells):
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def _extract_pdf_tables(data: bytes, warnings=None, stats=None) -> str:
    """用 pdfplumber 抽 PDF 里的表格（转成 "a | b" 文本）；失败写 warning 并返回 ""。"""
    try:
        import pdfplumber
    except ImportError:
        if warnings is not None:
            warnings.append("未安装 pdfplumber，未抽取 PDF 表格")
        return ""
    import io

    out = []
    try:
        max_pages = _max_pdf_pages()
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for i, page in enumerate(pdf.pages):
                if i >= max_pages:
                    break
                for table in (page.extract_tables() or []):
                    text = _format_table(table)
                    if text.strip():
                        out.append(text)
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"PDF 表格抽取失败：{type(exc).__name__}")
        return ""
    if stats is not None:
        stats["tables"] = len(out)
    return "\n\n".join(out)


def _ocr_pdf(data: bytes, warnings=None, stats=None, pages=None) -> str:
    """扫描版/缺文本页 → 用 pytesseract OCR。

    pages 为 1-based 页码列表时只 OCR 这些页（混合 PDF 逐页 OCR），
    不传则 OCR 全部页；两者都受 MKAI_MAX_OCR_PAGES 限制。失败写 warning 并返回 ""。
    """
    try:
        import pytesseract
        import pdfplumber
    except ImportError:
        if warnings is not None:
            warnings.append("未安装 OCR 依赖（pytesseract/pdfplumber），未执行 OCR")
        return ""
    import io

    parts = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            total = len(pdf.pages)
            max_pages = _max_ocr_pages()
            if pages is None:
                targets = list(range(1, total + 1))
                limited_note = f"【文档共 {total} 页，仅 OCR 前 {max_pages} 页】"
                limited_warning = f"扫描版 PDF 共 {total} 页，仅 OCR 前 {max_pages} 页"
            else:
                targets = sorted({
                    int(p) for p in pages
                    if isinstance(p, int) and 1 <= p <= total
                })
                limited_note = (
                    f"【共 {len(targets)} 页缺少文本，仅 OCR 前 {max_pages} 页】"
                )
                limited_warning = (
                    f"PDF 有 {len(targets)} 页缺少文本，仅 OCR 前 {max_pages} 页"
                    f"（受 MKAI_MAX_OCR_PAGES 限制）"
                )
            selected = targets[:max_pages]
            for page_no in selected:
                img = pdf.pages[page_no - 1].to_image(resolution=150).original
                parts.append(pytesseract.image_to_string(img) or "")
            if len(targets) > max_pages:
                parts.append(limited_note)
                if warnings is not None:
                    warnings.append(limited_warning)
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"PDF OCR 失败：{type(exc).__name__}")
        return ""
    text = "\n\n".join(p.strip() for p in parts if p.strip())
    if stats is not None and text:
        stats["ocr"] = True
    return text


def _call_pdf_helper(fn, data: bytes, warnings, stats, pages=None):
    """调用 PDF 辅助函数；兼容测试里 monkeypatch 的单参数 lambda / 无 pages 假函数。"""
    candidates = []
    if pages is not None:
        candidates.append(((data, warnings, stats), {"pages": pages}))
    candidates.extend([
        ((data, warnings, stats), {}),
        ((data, warnings), {}),
        ((data,), {}),
    ])
    for args, kwargs in candidates:
        try:
            return fn(*args, **kwargs)
        except TypeError:
            if args == (data,):
                raise


def _extract_image(data: bytes) -> str:
    """图片（.png/.jpg）→ 文字。优先视觉模型描述 + OCR；都没有就报错。"""
    # 1) 外部视觉模型（MKAI_LLM_BASE_URL 或 Ollama 视觉模型）→ 画面描述
    try:
        from backend import llm
        if llm._openai_base_url() or _ollama_has_vision():
            desc = llm.chat_with_vision(
                "请用中文描述这张图片：可见文字（逐条列出）、主要内容、类型（截图/图表/照片等）。",
                data,
            )
            if desc and desc.strip():
                return "【图片内容】\n" + desc.strip()
    except Exception:
        pass   # 视觉模型不可用 → 退回 OCR

    # 2) OCR 兜底
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        raise ValueError("图片没有视觉模型可用，且未安装 pytesseract + Pillow（OCR）")
    import io

    try:
        img = Image.open(io.BytesIO(data))
        text = pytesseract.image_to_string(img) or ""
    except Exception as exc:
        raise ValueError(f"图片 OCR 失败：{exc}")
    if not text.strip():
        raise ValueError("图片里没 OCR 到文字，也没配视觉模型")
    return text


def _ollama_has_vision():
    """检查本地 Ollama 是否装了视觉模型（qwen2.5vl / llava 之类）。"""
    try:
        import requests
        from backend.llm import OLLAMA_HOST
        r = requests.get(OLLAMA_HOST + "/api/tags", timeout=5)
        names = " ".join(m.get("name", "") for m in r.json().get("models", []))
        return any(k in names for k in ("vl", "llava", "vision", "minicpm-v", "gemma3"))
    except Exception:
        return False


def _extract_pdf_with_meta(data: bytes):
    """用 pypdf 逐页抽文本；再补 pdfplumber 抽表格；抽不到文字就试 OCR。

    返回 (text, meta)；解析异常/限制写入 meta["warnings"]，不再静默吞掉。
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("没有安装 pypdf，无法解析 PDF")

    import io
    warnings = []
    stats = {"tables": 0, "ocr": False}
    reader = PdfReader(io.BytesIO(data))
    total = len(reader.pages)
    max_pages = _max_pdf_pages()
    page_texts = []
    failed_pages = []
    for i, page in enumerate(reader.pages):
        if i >= max_pages:
            break
        try:
            page_text = page.extract_text() or ""
        except Exception:
            failed_pages.append(i + 1)
            page_text = ""
        page_texts.append(page_text)
    if failed_pages:
        shown = "、".join(str(p) for p in failed_pages[:10])
        if len(failed_pages) > 10:
            shown += " 等"
        warnings.append(f"第 {shown} 页文本抽取失败")

    # 逐页文本量判断：空白/有效字符过少的页视为缺文本页（混合 PDF 只 OCR 这些页）
    ocr_candidates = [
        index + 1
        for index, page_text in enumerate(page_texts)
        if len(re.sub(r"\s+", "", page_text)) < OCR_MIN_PAGE_CHARS
    ]
    max_ocr = _max_ocr_pages()
    ocr_targets = ocr_candidates[:max_ocr]
    ocr_limited = ocr_candidates[max_ocr:]
    ocr_used = False
    if ocr_candidates and len(ocr_candidates) == len(page_texts):
        # 全部页都缺文本（扫描版 PDF）：一次 OCR 按页顺序拼接
        ocr = _call_pdf_helper(_ocr_pdf, data, warnings, stats, pages=ocr_targets)
        if ocr.strip():
            page_texts = [ocr]
            ocr_used = True
    elif ocr_targets:
        # 混合 PDF：只 OCR 缺文本页，OCR 文本按原页码替换/回填
        for page_no in ocr_targets:
            ocr_page = _call_pdf_helper(
                _ocr_pdf, data, warnings, stats, pages=[page_no]
            )
            if ocr_page and ocr_page.strip() and page_no - 1 < len(page_texts):
                page_texts[page_no - 1] = ocr_page.strip()
                ocr_used = True
    text = "\n\n".join(p.strip() for p in page_texts if p.strip())
    if ocr_limited:
        note = f"【共 {len(ocr_candidates)} 页缺少文本，仅 OCR 前 {max_ocr} 页】"
        text = (text + "\n\n" + note).strip() if text.strip() else note
        warnings.append(
            f"PDF 有 {len(ocr_candidates)} 页缺少文本，仅 OCR 前 {max_ocr} 页"
            f"（受 MKAI_MAX_OCR_PAGES 限制）"
        )
    elif ocr_candidates and not ocr_used:
        warnings.append(
            f"有 {len(ocr_candidates)} 页缺少文本（未成功 OCR，可能为扫描页）"
        )

    # 表格：pdfplumber 抽出来拼成 "a | b" 文本（pypdf 只给纯文本流，表格会散）
    tables = _call_pdf_helper(_extract_pdf_tables, data, warnings, stats)
    if tables:
        text = (text + "\n\n【表格】\n" + tables).strip()

    if total > max_pages:
        note = f"【文档共 {total} 页，仅解析前 {max_pages} 页】"
        text = (text + "\n\n" + note).strip() if text.strip() else note
        warnings.append(f"PDF 共 {total} 页，仅解析前 {max_pages} 页")
    if not text.strip() and not warnings:
        warnings.append("PDF 未抽取到文本")
    # 逐页 OCR 失败可能重复写同一 warning，按出现顺序去重
    warnings[:] = list(dict.fromkeys(warnings))
    meta = {
        "format": "pdf",
        "pages": total,
        "ocr": bool(ocr_used or stats.get("ocr")),
        "tables": int(stats.get("tables") or 0),
        "warnings": warnings,
        "chars": len(text),
    }
    return text, meta


def _extract_pdf(data: bytes) -> str:
    """兼容旧调用：只返回 PDF 文本。"""
    return _extract_pdf_with_meta(data)[0]


def _extract_docx(data: bytes) -> str:
    """用 python-docx 抽段落 + 表格文本。"""
    try:
        import docx
        from io import BytesIO
    except ImportError:
        raise ValueError("没有安装 python-docx，无法解析 docx")

    document = docx.Document(BytesIO(data))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def extract_text(filename: str, data: bytes, meta=None) -> str:
    """按扩展名抽文本。失败会 raise ValueError（带中文原因）。

    传入 meta dict 时顺带填充解析元数据（extract_text_with_meta 使用）。
    """
    suffix = Path(filename or "").suffix.lower()
    if isinstance(meta, dict):
        meta.setdefault("format", suffix.lstrip("."))
        meta.setdefault("pages", None)
        meta.setdefault("ocr", False)
        meta.setdefault("tables", 0)
        meta.setdefault("warnings", [])
        meta.setdefault("chars", 0)

    if suffix in (".txt", ".md"):
        text = _extract_txt(data)
    elif suffix == ".pdf":
        text, pdf_meta = _extract_pdf_with_meta(data)
        if isinstance(meta, dict):
            meta.update(pdf_meta)
            meta["chars"] = len(text)
        return text
    elif suffix == ".docx":
        text = _extract_docx(data)
    elif suffix in (".srt", ".vtt"):
        text = _extract_subtitle(data)
    elif suffix in (".html", ".htm"):
        text = _extract_html(data)
    elif suffix in (".png", ".jpg", ".jpeg"):
        text = _extract_image(data)
    else:
        raise ValueError(f"不支持的文件类型：{suffix or '（无扩展名）'}")
    if isinstance(meta, dict):
        meta["chars"] = len(text)
    return text


def extract_text_with_meta(filename: str, data: bytes):
    """按扩展名抽文本并返回解析元数据：返回 (text, meta)。

    meta 统一包含 format/pages/ocr/tables/warnings/chars；失败仍 raise ValueError。
    兼容测试里 monkeypatch 单参/双参 extract_text 的情形。
    """
    suffix = Path(filename or "").suffix.lower()
    meta = {
        "format": suffix.lstrip("."),
        "pages": None,
        "ocr": False,
        "tables": 0,
        "warnings": [],
        "chars": 0,
    }
    try:
        text = extract_text(filename, data, meta)
    except TypeError:
        text = extract_text(filename, data)
        meta["chars"] = len(text)
    return text, meta
