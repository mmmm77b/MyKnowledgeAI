import json

from backend.database import get_connection
from backend.chunking import split_text
from backend.embedding import BATCH_SIZE, get_embeddings


def save_document_chunks(document_id: int, text: str):
    """切分文档，批量生成向量并保存到数据库。

    原来是逐条调 Ollama（每条约 2.1 秒），一篇 38 段的文章光算向量就要 80 秒。
    改成按 BATCH_SIZE 分批后，同样 38 段只需几秒。
    """

    chunks = split_text(text)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        # 删除该文档以前的知识片段
        cursor.execute(
            "DELETE FROM chunks WHERE document_id = ?",
            (document_id,)
        )

        for start in range(0, len(chunks), BATCH_SIZE):
            batch = chunks[start:start + BATCH_SIZE]
            vectors = get_embeddings(batch)

            for offset, (chunk, vector) in enumerate(zip(batch, vectors)):
                cursor.execute(
                    """
                    INSERT INTO chunks
                    (document_id, chunk_index, content, embedding)
                    VALUES (?, ?, ?, ?)
                    """,
                    (document_id, start + offset, chunk, json.dumps(vector))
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
