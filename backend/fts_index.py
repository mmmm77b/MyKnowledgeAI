"""关键词检索的 FTS5 索引（SQLite 模式）。

- chunks_fts：FTS5 虚表（chunk_id UNINDEXED, tokens）
- 中文按 bigram 切词，英文按词，写入 tokens 列
- 查询用 MATCH + bm25() 打分，JOIN chunks 取回正文
- 任何写入/删除 chunks 的地方都要同步维护（chunk_service / delete_document）
- 如果 FTS 和 chunks 数量对不上（比如测试里直插了 chunks）→ 自动重建
"""

import re

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]+")


def tokenize(text):
    """中英文分词：英文按词小写，中文按 bigram。"""
    tokens = []
    for word in _TOKEN_RE.findall(text or ""):
        if re.fullmatch(r"[a-zA-Z0-9]+", word):
            tokens.append(word.lower())
        else:
            tokens.extend(word[i:i + 2] for i in range(len(word) - 1))
    return tokens


# 查询里的疑问词/客套词：不删的话 bigram OR 会被「怎么」「什么」这类高频词淹没，
# 把无关片段也召回进来（如「戚风蛋糕怎么烤不塌」匹配到「怎么」）。只用于 query 侧，
# 索引/正文分词仍用 tokenize，避免影响原文召回。
_QUERY_STOP_PHRASES = (
    "是什么", "为什么", "怎么样", "怎么", "什么", "哪个", "哪些", "多少", "如何",
    "是否", "能不能", "可以", "请问", "帮我", "一下", "介绍", "告诉我", "告诉",
    "解释", "说明", "怎么说", "叫什么", "有哪些", "做什么", "干什么", "怎样",
)
_QUERY_STOP_RE = re.compile(
    "|".join(re.escape(p) for p in sorted(_QUERY_STOP_PHRASES, key=len, reverse=True))
)


def tokenize_query(text):
    """查询专用分词：先去掉疑问词/客套词，再按 tokenize 切。"""
    return tokenize(_QUERY_STOP_RE.sub(" ", text or ""))


def fts_available(conn):
    """当前库有没有 chunks_fts 表（老库 / PG 模式可能没有）。"""
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='chunks_fts'"
        ).fetchone()
        return row is not None
    except Exception:
        return False


def index_chunk(conn, chunk_id, content):
    """写入/更新一个 chunk 的 FTS 行（先删再插，幂等）。"""
    if not fts_available(conn):
        return
    conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (chunk_id,))
    tokens = " ".join(tokenize(content))
    # 即使 tokens 为空也插一行 → 行数始终和 chunks 一致，ensure_synced 不会误判
    conn.execute(
        "INSERT INTO chunks_fts (chunk_id, tokens) VALUES (?, ?)",
        (chunk_id, tokens),
    )


def delete_document_chunks(conn, document_id):
    """删文档时清掉它所有 chunk 的 FTS 行。"""
    if not fts_available(conn):
        return
    conn.execute(
        "DELETE FROM chunks_fts WHERE chunk_id IN "
        "(SELECT id FROM chunks WHERE document_id = ?)",
        (document_id,),
    )


def rebuild(conn):
    """全量重建 FTS（幂等）。"""
    if not fts_available(conn):
        return
    conn.execute("DELETE FROM chunks_fts")
    rows = conn.execute("SELECT id, content FROM chunks").fetchall()
    for row in rows:
        tokens = " ".join(tokenize(row[1] or ""))
        conn.execute(
            "INSERT INTO chunks_fts (chunk_id, tokens) VALUES (?, ?)",
            (row[0], tokens),
        )


def ensure_synced(conn):
    """数量对不上（直插 chunks / 老库）→ 重建。返回是否重建过。"""
    if not fts_available(conn):
        return False
    try:
        chunks_n = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        fts_n = conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
    except Exception:
        return False
    if chunks_n != fts_n:
        rebuild(conn)
        conn.commit()
        return True
    return False


def search(conn, query, top_k=5, user_id=None):
    """FTS5 检索。返回 [{chunk_id, document_id, chunk_index, content, score}]。

    bm25() 返回负数（越小越相关）→ 取反成正分，方便和向量分数一起看。
    """
    tokens = tokenize_query(query)
    if not tokens:
        return []
    if not fts_available(conn):
        return []
    ensure_synced(conn)

    # OR 组合所有 token（MATCH 语法：token1 OR token2）
    match_expr = " OR ".join('"' + t.replace('"', "") + '"' for t in tokens if t)
    if not match_expr:
        return []

    sql = """
        SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content,
               bm25(chunks_fts) AS rank
        FROM chunks_fts
        JOIN chunks c ON c.id = chunks_fts.chunk_id
        WHERE chunks_fts MATCH ?
    """
    params = [match_expr]
    if user_id is not None:
        sql += " AND c.document_id IN (SELECT id FROM documents WHERE user_id = ?)"
        params.append(user_id)
    sql += " ORDER BY rank LIMIT ?"
    params.append(top_k)

    try:
        rows = conn.execute(sql, params).fetchall()
    except Exception:
        return []

    out = []
    for row in rows:
        rank = row["rank"] if hasattr(row, "keys") else row[4]
        out.append({
            "chunk_id": row["chunk_id"] if hasattr(row, "keys") else row[0],
            "document_id": row["document_id"] if hasattr(row, "keys") else row[1],
            "chunk_index": row["chunk_index"] if hasattr(row, "keys") else row[2],
            "content": row["content"] if hasattr(row, "keys") else row[3],
            "score": -float(rank or 0),
        })
    return out
