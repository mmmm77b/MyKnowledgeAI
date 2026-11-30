import json

from backend.database import get_connection
from backend.chunking import split_text
from backend.embedding import get_embedding


def save_document_chunks(document_id: int, text: str):
    """切分文档，为每个知识片段生成向量并保存到数据库"""

    chunks = split_text(text)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        # 删除该文档以前的知识片段
        cursor.execute(
            "DELETE FROM chunks WHERE document_id = ?",
            (document_id,)
        )

        for index, chunk in enumerate(chunks):
            # 调用 Ollama 生成向量
            vector = get_embedding(chunk)
            print(f"片段 {index} 的向量：len({vector}) = {len(vector)}")

            # 将向量转换成 JSON 字符串
            embedding_json = json.dumps(vector)

            # 保存片段内容和向量
            cursor.execute(
                """
                INSERT INTO chunks
                (document_id, chunk_index, content, embedding)
                VALUES (?, ?, ?, ?)
                """,
                (document_id, index, chunk, embedding_json)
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
