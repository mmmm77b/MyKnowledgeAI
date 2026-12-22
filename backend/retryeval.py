"""向量检索（sqlite-vec 的 vec0 虚表 KNN；没装扩展时回退全表扫描）。"""

import os

from backend.database import get_connection, vec_available
from backend.embedding import get_embedding
from backend.similarity import cosine_similarity


def _serialize(vector):
    import sqlite_vec
    return sqlite_vec.serialize_float32(list(vector))


def _knn_search(conn, query_vector, top_k, user_id=None):
    """用 chunk_vec 虚表做 KNN（cosine 距离）。返回 [] 表示没索引可用。

    user_id 给了 → 用 vec0 的 user_id 元数据列在 SQL 里过滤（WHERE v.user_id = ?）。
    旧做法「先全局 KNN 取 top-k，再在 Python 里按 user_id 过滤」会在其他用户
    chunk 很多时把目标用户的命中挤出 k → 漏检；现在过滤在 KNN 过程里做。
    """
    try:
        if user_id is None:
            rows = conn.execute(
                """
                SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content,
                       v.distance AS distance
                FROM chunk_vec v
                JOIN chunks c ON c.id = v.chunk_id
                WHERE v.embedding MATCH ? AND k = ?
                ORDER BY v.distance
                """,
                (_serialize(query_vector), top_k),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content,
                       v.distance AS distance
                FROM chunk_vec v
                JOIN chunks c ON c.id = v.chunk_id
                WHERE v.embedding MATCH ? AND k = ? AND v.user_id = ?
                ORDER BY v.distance
                """,
                (_serialize(query_vector), top_k, int(user_id)),
            ).fetchall()
    except Exception:
        return []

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
    """老的全表扫描（sqlite-vec 不可用 / 没有 chunk_vec 时的兜底）。

    规模保护：候选 chunk 超过 MKAI_SCAN_MAX_CHUNKS（默认 5000）时直接返回 []，
    避免几万 chunk 时把全部 embedding 读进内存算余弦（慢/占内存）。
    """
    import json

    try:
        max_chunks = int(os.environ.get("MKAI_SCAN_MAX_CHUNKS", "5000") or "5000")
    except ValueError:
        max_chunks = 5000
    n = conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE embedding IS NOT NULL AND embedding != ''"
    ).fetchone()[0]
    if max_chunks > 0 and n > max_chunks:
        return []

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


def _vector_backends():
    """向量检索后端链（按优先级）：sqlite-vec → pgvector → 全表余弦扫描。

    每一项是 (name, available_fn, search_fn)；search_fn 签名
         fn(conn, query_vector, top_k, user_id=None) -> list
    运行时按顺序试：available 为真 → 调 search → 有结果就返回；
    没有就继续下一项（最后一项 scan 永远 available）。

    为了测试能 monkeypatch，available_fn 是从本模块 / database 模块的全局现取。
    """
    from backend import database as _db

    return [
        ("sqlite-vec", vec_available, _knn_search),
        ("pgvector", _db.pgvector_available, _pgvector_search),
        ("scan", lambda: True, _scan_search),
    ]


def search_similar_chunks(query: str, top_k: int = 3, user_id=None,
                          backend_name=None):
    """根据用户问题，从知识库中检索最相关的知识片段。

    向量检索走后端链（sqlite-vec 的 vec0 KNN → PG pgvector `<=>` KNN →
    全表 cosine 扫描），谁先「可用 + 有结果」就用谁。
    user_id 给了 → 只在该用户的文档里检索（多用户数据隔离）。
    backend_name 给了 → 只用那个后端（调试/测试用）；没给 → 走链。
    """
    if not query.strip():
        raise ValueError("搜索问题不能为空")
    if top_k < 1:
        raise ValueError("top_k 必须大于 0")

    query_vector = get_embedding(query)
    conn = get_connection()
    try:
        backends = _vector_backends()
        if backend_name is not None:
            backends = [b for b in backends if b[0] == backend_name]

        for name, available, search in backends:
            try:
                if not available():
                    continue
                results = search(conn, query_vector, top_k, user_id=user_id)
                if results:
                    return results
            except Exception:
                continue   # 这个后端出错 → 试下一个（兜底是 scan，不会崩）

        return []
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
