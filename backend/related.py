"""跨文档知识关联：按文档平均向量找相似文档。

每篇文档取所有片段向量的均值作为文档向量，再与同一用户的其他文档算余弦相似度。
只依赖已有的 chunks.embedding，不额外调用模型。
"""

import json

from backend.database import get_connection
from backend.similarity import cosine_similarity


def _doc_vectors(conn, user_id):
    """返回 {document_id: (title, 平均向量)}；没有向量或解析失败的片段跳过。"""
    rows = conn.execute(
        """
        SELECT c.document_id, c.embedding, d.title, d.filename
        FROM chunks c JOIN documents d ON d.id = c.document_id
        WHERE d.user_id = ? AND c.embedding IS NOT NULL AND c.embedding != ''
        """,
        (user_id,),
    ).fetchall()
    sums = {}
    counts = {}
    meta = {}
    for row in rows:
        try:
            vector = json.loads(row["embedding"])
        except (TypeError, ValueError):
            continue
        if not isinstance(vector, list) or not vector:
            continue
        try:
            vector = [float(x) for x in vector]
        except (TypeError, ValueError):
            continue
        doc_id = row["document_id"]
        meta[doc_id] = row["title"] or row["filename"] or f"文档 #{doc_id}"
        if doc_id not in sums:
            sums[doc_id] = vector
            counts[doc_id] = 1
        elif len(sums[doc_id]) == len(vector):
            sums[doc_id] = [a + b for a, b in zip(sums[doc_id], vector)]
            counts[doc_id] += 1
    return {
        doc_id: (meta[doc_id], [x / counts[doc_id] for x in sums[doc_id]])
        for doc_id in sums
    }


def related_documents(document_id, user_id, top_k=5):
    """返回与指定文档最相似的其他文档列表（按相似度降序）。

    文档不存在/不属于该用户 → None（调用方返回 404）；
    文档没有可用向量 → []。
    """
    conn = get_connection()
    try:
        exists = conn.execute(
            "SELECT id FROM documents WHERE id = ? AND user_id = ?",
            (document_id, user_id),
        ).fetchone()
        if exists is None:
            return None
        vectors = _doc_vectors(conn, user_id)
    finally:
        conn.close()

    target = vectors.get(document_id)
    if not target:
        return []
    target_vector = target[1]
    scored = []
    for doc_id, (title, vector) in vectors.items():
        if doc_id == document_id or len(vector) != len(target_vector):
            continue
        score = cosine_similarity(target_vector, vector)
        if score <= 0:
            continue
        scored.append({
            "document_id": doc_id,
            "title": title,
            "score": round(score, 4),
        })
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:top_k]
