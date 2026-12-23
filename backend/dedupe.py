"""收录前相似去重：轻量标题 n-gram Jaccard，不调用 embedding。

同一事件常被多个源用不同 URL 报道。字面 md5 / source_url 去重挡不住这种情况，
这里用标题 2-gram（中文）与词（英文）Jaccard 相似度，在最近 N 天的本人文档里
找最相似的一篇；阈值与天数可用环境变量调整：

- MKAI_TITLE_DEDUP_THRESHOLD  0~1，默认 0.75
- MKAI_TITLE_DEDUP_DAYS       最近 N 天，默认 30（0 = 不限时间）
"""

import os
import re
from datetime import datetime, timedelta, timezone

from backend.database import get_connection

DEFAULT_TITLE_THRESHOLD = 0.75
DEFAULT_RECENT_DAYS = 30


def dedupe_threshold():
    raw = (os.environ.get("MKAI_TITLE_DEDUP_THRESHOLD") or "").strip()
    if not raw:
        return DEFAULT_TITLE_THRESHOLD
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_TITLE_THRESHOLD
    if value <= 0 or value > 1:
        return DEFAULT_TITLE_THRESHOLD
    return value


def dedupe_days():
    raw = (os.environ.get("MKAI_TITLE_DEDUP_DAYS") or "").strip()
    if not raw:
        return DEFAULT_RECENT_DAYS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_RECENT_DAYS
    return value if value >= 0 else DEFAULT_RECENT_DAYS


def title_ngrams(title):
    """标题切 n-gram：中文连续段取 2 字滑窗（单字保留），英文/数字按词。"""
    text = (title or "").lower()
    grams = set()
    for token in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text):
        if re.match(r"[\u4e00-\u9fff]", token):
            if len(token) == 1:
                grams.add(token)
            else:
                grams.update(token[i:i + 2] for i in range(len(token) - 1))
        else:
            grams.add(token)
    return grams


def title_similarity(left, right):
    """标题 Jaccard 相似度（0~1）；空标题返回 0。"""
    a = title_ngrams(left)
    b = title_ngrams(right)
    if not a or not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def _parse_created_at(value):
    if not value:
        return None
    raw = str(value).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def find_similar_document(user_id, title, threshold=None, days=None,
                          source_url=None, exclude_document_id=None):
    """在最近 N 天本人文档里找标题最相似且 >= 阈值的一篇。

    返回 {"document_id", "title", "similarity", "source_url"} 或 None。
    不调用 embedding，纯字符 n-gram Jaccard；阈值默认读环境变量。
    """
    if not title_ngrams(title):
        return None
    limit = dedupe_threshold() if threshold is None else float(threshold)
    if limit <= 0 or limit > 1:
        limit = DEFAULT_TITLE_THRESHOLD
    recent_days = dedupe_days() if days is None else int(days)
    cutoff = None
    if recent_days and recent_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=recent_days)

    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, title, filename, source_url, status, created_at "
            "FROM documents WHERE user_id = ? ORDER BY id DESC LIMIT 500",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    best = None
    best_score = 0.0
    for row in rows:
        doc_id = row["id"]
        if exclude_document_id is not None and doc_id == exclude_document_id:
            continue
        if (row["status"] or "active") == "skipped":
            continue
        if cutoff is not None:
            created = _parse_created_at(row["created_at"])
            if created is not None and created < cutoff:
                continue
        candidate_title = row["title"] or row["filename"] or ""
        score = title_similarity(title, candidate_title)
        if score > best_score:
            best_score = score
            best = row
    if best is None or best_score < limit:
        return None
    return {
        "document_id": best["id"],
        "title": best["title"] or best["filename"] or f"文档 #{best['id']}",
        "similarity": round(best_score, 4),
        "source_url": best["source_url"] or "",
    }
