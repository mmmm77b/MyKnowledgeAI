"""向量检索（sqlite-vec 的 vec0 虚表 KNN；没装扩展时回退全表扫描）。"""

from backend.database import get_connection, vec_available
from backend.embedding import get_embedding
from backend.similarity import cosine_similarity


def _serialize(vector):
    import sqlite_vec
    return sqlite_vec.serialize_float32(list(vector))


def _knn_search(conn, query_vector, top_k, user_id=None):
    """用 chunk_vec 虚表做 KNN（cosine 距离）。返回 [] 表示没索引可用。

    user_id 给了 → 只看该用户的文档（JOIN documents）。
    注意：sqlite-vec 的 k= 之外再加 JOIN 过滤可能不被支持 —— 所以这里
    先按大一点的 k 取，再用文档归属过滤。
    """
    fetch_k = top_k if user_id is None else max(top_k * 5, 50)
    try:
        rows = conn.execute(
            """
            SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content,
                   v.distance AS distance
            FROM chunk_vec v
            JOIN chunks c ON c.id = v.chunk_id
            WHERE v.embedding MATCH ? AND k = ?
            ORDER BY v.distance
            """,
            (_serialize(query_vector), fetch_k),
        ).fetchall()
    except Exception:
        return []

    if user_id is not None:
        allowed = {r[0] for r in conn.execute(
            "SELECT id FROM documents WHERE user_id = ?", (user_id,))}
        rows = [r for r in rows if r["document_id"] in allowed][:top_k]

    return [
        {
            "chunk_id": row["chunk_id"],
            "document_id": row["document_id"],
            "chunk_index": row["chunk_index"],
            "content": row["content"],
            # distance 是 cosine 距离（0=完全相似）；转成 0~1 的相似度分
            "score": round(1.0 - float(row["distance"]), 6),
        }
        for row in rows
    ]


def _scan_search(conn, query_vector, top_k, user_id=None):
    """老的全表扫描（sqlite-vec 不可用 / 没有 chunk_vec 时的兜底）。"""
    import json

    rows = conn.execute("""
        SELECT id, document_id, chunk_index, content, embedding
        FROM chunks
        WHERE embedding IS NOT NULL
          AND embedding != ''
    """).fetchall()

    allowed = None
    if user_id is not None:
        allowed = {r[0] for r in conn.execute(
            "SELECT id FROM documents WHERE user_id = ?", (user_id,))}

    results = []
    for row in rows:
        if allowed is not None and row["document_id"] not in allowed:
            continue
        chunk_vector = json.loads(row["embedding"])
        if len(chunk_vector) != len(query_vector):
            continue
        results.append({
            "chunk_id": row["id"],
            "document_id": row["document_id"],
            "chunk_index": row["chunk_index"],
            "content": row["content"],
            "score": cosine_similarity(query_vector, chunk_vector),
        })
    results.sort(key=lambda item: item["score"], reverse=True)
    return results[:top_k]


def _pgvector_search(conn, query_vector, top_k, user_id=None):
    """Postgres pgvector KNN（`<=>` 余弦距离）。返回 [] 表示没有向量索引可用。"""
    try:
        vec_literal = "[" + ",".join(str(float(x)) for x in query_vector) + "]"
        sql = """
            SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content,
                   (c.embedding_vec <=> ?::vector) AS distance
            FROM chunks c
            WHERE c.embedding_vec IS NOT NULL
        """
        params = [vec_literal]
        if user_id is not None:
            sql += " AND c.document_id IN (SELECT id FROM documents WHERE user_id = ?)"
            params.append(user_id)
        sql += " ORDER BY c.embedding_vec <=> ?::vector LIMIT ?"
        params.extend([vec_literal, top_k])
        rows = conn.execute(sql, tuple(params)).fetchall()
    except Exception:
        return []

    return [
        {
            "chunk_id": row["chunk_id"],
            "document_id": row["document_id"],
            "chunk_index": row["chunk_index"],
            "content": row["content"],
            "score": round(1.0 - float(row["distance"]), 6),
        }
        for row in rows
    ]


def search_similar_chunks(query: str, top_k: int = 3, user_id=None):
    """根据用户问题，从知识库中检索最相关的知识片段。

    优先走 sqlite-vec 的 vec0 KNN（chunk_vec 虚表）；PG 模式走 pgvector
    的 `<=>` 余弦 KNN；都没有就退回原来的全表 cosine 扫描。
    user_id 给了 → 只在该用户的文档里检索（多用户数据隔离）。
    """
    if not query.strip():
        raise ValueError("搜索问题不能为空")
    if top_k < 1:
        raise ValueError("top_k 必须大于 0")

    query_vector = get_embedding(query)
    conn = get_connection()
    try:
        if vec_available():
            try:
                results = _knn_search(conn, query_vector, top_k, user_id=user_id)
                if results:
                    return results
            except Exception:
                pass   # 索引/表异常 -> 退回扫描
        else:
            from backend.database import pgvector_available
            if pgvector_available():
                try:
                    results = _pgvector_search(conn, query_vector, top_k, user_id=user_id)
                    if results:
                        return results
                except Exception:
                    pass
        return _scan_search(conn, query_vector, top_k, user_id=user_id)
    finally:
        conn.close()


if __name__ == "__main__":
    question = "什么是 RAG？"
    results = search_similar_chunks(question, top_k=3)
    print("搜索问题：", question)
    print("=" * 50)
    for item in results:
        print("知识片段：", item["content"])
        print("相似度：", round(item["score"], 4))
        print("-" * 50)
