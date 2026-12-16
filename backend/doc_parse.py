"""上传文件的文本抽取：.txt / .pdf / .docx -> 纯文本。

PDF 用 pypdf，docx 用 python-docx（都是纯 Python，没系统依赖）。
"""

from pathlib import Path

SUPPORTED_EXTS = (".txt", ".pdf", ".docx", ".md")


def _extract_txt(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("文件编码必须为 UTF-8")


def _extract_pdf(data: bytes) -> str:
    """用 pypdf 逐页抽文本。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("没有安装 pypdf，无法解析 PDF")

    import io
    reader = PdfReader(io.BytesIO(data))
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            parts.append("")
    return "\n\n".join(p for p in parts if p.strip())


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

    raise ValueError(f"不支持的文件类型：{suffix or '（无扩展名）'}")
