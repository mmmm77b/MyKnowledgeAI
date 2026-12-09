"""一次性修复存量脏切片：对每个文档重新清洗 + 切片 + 向量化。

背景：早期抓取的正文没清洗，chunk 里混着大量网页噪音换行
（实测一个 300 字 chunk 有 62 个空行），导致前端引用显示大片空白。

用法：
    .venv\\Scripts\\python.exe scripts\\clean_chunks.py

注意：会重新调用 Ollama 向量化（批量，几十秒内）。笔记（summary）不动。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.chunk_service import clean_text, save_document_chunks
from backend.database import get_connection


def main():
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, filename, LENGTH(content) AS n FROM documents "
            "WHERE content IS NOT NULL AND content != '' ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    print(f"共 {len(rows)} 篇文档待处理")
    for row in rows:
        doc_id = row["id"]
        conn = get_connection()
        try:
            content = conn.execute(
                "SELECT content FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()["content"]
        finally:
            conn.close()

        before = clean_text(content)
        print(f"doc {doc_id} ({row['filename'][:30]}): 原文 {len(content)} 字 -> 清洗后 {len(before)} 字", end=" ")
        try:
            total = save_document_chunks(doc_id, before)
            print(f"-> 重切 {total} 个片段")
        except Exception as exc:
            print(f"-> 失败：{exc}")


if __name__ == "__main__":
    main()
