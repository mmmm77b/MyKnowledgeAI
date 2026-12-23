"""上传文件的文本抽取：.txt / .md / .pdf / .docx / .srt / .vtt / .html / .htm -> 纯文本。

PDF 用 pypdf，docx 用 python-docx（都是纯 Python，没系统依赖）。
字幕 (.srt/.vtt) 转成带时间戳的文本（见 video_source）。
本地 HTML 用标准库 html.parser 抽 <title> 与正文，跳过 script/style 等。
"""

import os
import re
from html.parser import HTMLParser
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


class _HTMLTextExtractor(HTMLParser):
    """把 HTML 转成按块分行的纯文本：跳过 script/style/noscript/template/svg。"""

    _SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
    _BLOCK_TAGS = {
        "p", "div", "br", "li", "ul", "ol", "tr", "td", "th", "table",
        "h1", "h2", "h3", "h4", "h5", "h6", "article", "section",
        "header", "footer", "main", "aside", "nav", "blockquote", "pre", "hr", "title",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
        if tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if (tag or "").lower() in ("br", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag in self._SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if tag == "title":
            self._in_title = False
            self.parts.append("\n")
            return
        if tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        self.parts.append(data)


def _extract_html(data: bytes) -> str:
    """本地 .html/.htm → 纯文本：优先 <title> 作为首行，正文按块分行并压缩空白。"""
    try:
        raw_html = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw_html = data.decode("gb18030")
        except UnicodeDecodeError:
            raise ValueError("HTML 文件编码必须为 UTF-8 或 GBK/GB18030")
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    body_lines = []
    for line in "".join(parser.parts).splitlines():
        cleaned = re.sub(r"[^\S\n]+", " ", line).strip()
        if cleaned:
            body_lines.append(cleaned)
    out = []
    if title:
        out.append(title)
    if body_lines:
        if out:
            out.append("")
        out.extend(body_lines)
    return "\n".join(out).strip()


def _format_table(table):
    """把 pdfplumber 的 table（二维 list）转成一行行 "a | b | c" 的文本。"""
    lines = []
    for row in table or []:
        cells = [(c or "").replace("\n", " ").strip() for c in row]
        if any(cells):
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def _extract_pdf_tables(data: bytes) -> str:
    """用 pdfplumber 抽 PDF 里的表格（转成 "a | b" 文本）。没装/失败 → ""。"""
    try:
        import pdfplumber
    except ImportError:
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
    except Exception:
        return ""
    return "\n\n".join(out)


def _ocr_pdf(data: bytes) -> str:
    """扫描版 PDF（抽不到文本时）→ 用 pytesseract OCR。

    需要 pytesseract + 系统里的 tesseract 可执行；没有就返回 ""（不报错）。
    """
    try:
        import pytesseract
        import pdfplumber
    except ImportError:
        return ""
    import io

    parts = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            total = len(pdf.pages)
            max_pages = _max_ocr_pages()
            for i, page in enumerate(pdf.pages):
                if i >= max_pages:
                    break
                img = page.to_image(resolution=150).original
                parts.append(pytesseract.image_to_string(img) or "")
        if total > max_pages:
            parts.append(f"【文档共 {total} 页，仅 OCR 前 {max_pages} 页】")
    except Exception:
        return ""
    return "\n\n".join(p.strip() for p in parts if p.strip())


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


def _extract_pdf(data: bytes) -> str:
    """用 pypdf 逐页抽文本；再补 pdfplumber 抽表格；抽不到文字就试 OCR。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("没有安装 pypdf，无法解析 PDF")

    import io
    reader = PdfReader(io.BytesIO(data))
    total = len(reader.pages)
    max_pages = _max_pdf_pages()
    parts = []
    for i, page in enumerate(reader.pages):
        if i >= max_pages:
            break
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            parts.append("")
    text = "\n\n".join(p for p in parts if p.strip())

    # 表格：pdfplumber 抽出来拼成 "a | b" 文本（pypdf 只给纯文本流，表格会散）
    tables = _extract_pdf_tables(data)
    if tables:
        text = (text + "\n\n【表格】\n" + tables).strip()

    # 扫描版 PDF：一页文本都没抽到 → OCR 兜底
    if not text.strip():
        ocr = _ocr_pdf(data)
        if ocr.strip():
            return ocr
    if total > max_pages:
        note = f"【文档共 {total} 页，仅解析前 {max_pages} 页】"
        text = (text + "\n\n" + note).strip() if text.strip() else note
    return text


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


def extract_text(filename: str, data: bytes) -> str:
    """按扩展名抽文本。失败会 raise ValueError（带中文原因）。"""
    suffix = Path(filename or "").suffix.lower()

    if suffix in (".txt", ".md"):
        return _extract_txt(data)
    if suffix == ".pdf":
        return _extract_pdf(data)
    if suffix == ".docx":
        return _extract_docx(data)
    if suffix in (".srt", ".vtt"):
        return _extract_subtitle(data)
    if suffix in (".html", ".htm"):
        return _extract_html(data)
    if suffix in (".png", ".jpg", ".jpeg"):
        return _extract_image(data)

    raise ValueError(f"不支持的文件类型：{suffix or '（无扩展名）'}")
