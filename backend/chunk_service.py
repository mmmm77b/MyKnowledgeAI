import json
import os
import re

from backend.database import get_connection, vec_available, pgvector_available
from backend.chunking import split_text
from backend.embedding import BATCH_SIZE, get_embeddings


def _serialize_vector(vector):
    """把 Python 列表编成 sqlite-vec 要的 float32 二进制。"""
    import sqlite_vec
    return sqlite_vec.serialize_float32(list(vector))


def clean_text(text: str) -> str:
    """清洗网页抓来的正文：去掉连续空行和行内多余空白。

    网页布局会产生大量「\\n \\n\\n」式的噪音换行（实测一个 300 字的
    chunk 里最多有 62 个空行），不清洗会导致：
    1. 前端引用片段显示成大片空白
    2. 切片把 token 浪费在空白上，检索质量下降
    """
    if not text:
        return ""
    # 统一换行符 -> 去掉每行首尾空白 -> 丢掉纯空白行 -> 压缩连续空行
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    lines = [line for line in lines if line]
    cleaned = "\n".join(lines)
    # 行内连续空格压成一个
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def save_document_chunks(document_id: int, text: str):
    """切分文档，批量生成向量并保存到数据库。

    原来是逐条调 Ollama（每条约 2.1 秒），一篇 38 段的文章光算向量就要 80 秒。
    改成按 BATCH_SIZE 分批后，同样 38 段只需几秒。
    """

    cleaned = clean_text(text)
    from backend import app_settings
    if app_settings.semantic_chunk():
        from backend.chunking import split_text_semantic
        chunks = split_text_semantic(cleaned)
    else:
        chunks = split_text(cleaned)

    conn = get_connection()
    cursor = conn.cursor()
    use_vec = bool(vec_available())
    use_pgvec = bool(pgvector_available()) if not use_vec else False

    try:
        # 删除该文档以前的知识片段
        # 先删 chunk_vec（用 chunk_id 关联），再删 chunks
        if use_vec:
            cursor.execute(
                "DELETE FROM chunk_vec WHERE chunk_id IN "
                "(SELECT id FROM chunks WHERE document_id = ?)",
                (document_id,)
            )
        from backend import fts_index
        fts_index.delete_document_chunks(conn, document_id)   # FTS5 索引同步删除
        cursor.execute(
            "DELETE FROM chunks WHERE document_id = ?",
            (document_id,)
        )

        for start in range(0, len(chunks), BATCH_SIZE):
            batch = chunks[start:start + BATCH_SIZE]
            # 离线降级：embedding 模型（Ollama）不可用 → 只存文本 + FTS 关键词索引，
            # 向量留空。文档仍然能入库、能被关键词检索到，等 Ollama 起来后再补向量。
            try:
                vectors = get_embeddings(batch)
            except Exception as exc:
                print(f"[chunk_service] 向量化不可用（离线降级，仅存文本）：{exc}")
                vectors = [None] * len(batch)

            for offset, (chunk, vector) in enumerate(zip(batch, vectors)):
                cursor.execute(
                    """
                    INSERT INTO chunks
                    (document_id, chunk_index, content, embedding)
                    VALUES (?, ?, ?, ?)
                    """,
                    (document_id, start + offset, chunk,
                     json.dumps(vector) if vector is not None else None)
                )
                chunk_id = cursor.lastrowid
                fts_index.index_chunk(conn, chunk_id, chunk)   # FTS5 索引同步写入
                if vector is None:
                    continue
                if use_vec:
                    cursor.execute(
                        "INSERT INTO chunk_vec (chunk_id, embedding) VALUES (?, ?)",
                        (chunk_id, _serialize_vector(vector)),
                    )
                elif use_pgvec:
                    cursor.execute(
                        "UPDATE chunks SET embedding_vec = ?::vector WHERE id = ?",
                        ("[" + ",".join(str(float(x)) for x in vector) + "]", chunk_id),
                    )

        conn.commit()
        return len(chunks)

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    test_text = (
        "人工智能正在改变我们的生活。"
        "大语言模型可以帮助我们处理文本、回答问题和分析知识。"
    )

    total = save_document_chunks(999, test_text)
    print(f"成功保存 {total} 个知识片段及其向量")
