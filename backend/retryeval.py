import json

from backend.database import get_connection
from backend.embedding import get_embedding
from backend.similarity import cosine_similarity


def search_similar_chunks(query: str, top_k: int = 3):
    """根据用户问题，从知识库中检索最相关的知识片段"""

    if not query.strip():
        raise ValueError("搜索问题不能为空")

    if top_k < 1:
        raise ValueError("top_k 必须大于 0")

    # 1. 将用户问题转换成向量
    query_vector = get_embedding(query)

    # 2. 从数据库读取已有向量
    conn = get_connection()

    try:
        rows = conn.execute("""
            SELECT id, document_id, chunk_index, content, embedding
            FROM chunks
            WHERE embedding IS NOT NULL
              AND embedding != ''
        """).fetchall()
    finally:
        conn.close()

    # 3. 计算相似度
    results = []

    for row in rows:
        chunk_vector = json.loads(row["embedding"])

        if len(chunk_vector) != len(query_vector):
            continue

        score = cosine_similarity(
            query_vector,
            chunk_vector
        )

        results.append({
            "chunk_id": row["id"],
            "document_id": row["document_id"],
            "chunk_index": row["chunk_index"],
            "content": row["content"],
            "score": score
        })

    # 4. 按相似度从高到低排序
    results.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    # 5. 返回前 top_k 条结果
    return results[:top_k]


if __name__ == "__main__":
    question = "什么是 RAG？"

    results = search_similar_chunks(question, top_k=3)

    print("搜索问题：", question)
    print("=" * 50)

    for item in results:
        print("知识片段：", item["content"])
        print("相似度：", round(item["score"], 4))
        print("-" * 50)
