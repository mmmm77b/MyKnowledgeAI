"""embedding 模型版本化：记录库中向量由哪个模型/维度生成，换模型时能发现。

背景：`chunks.embedding` 和 `chunk_vec` 里的向量由 bge-m3（1024 维）生成。
如果换了 embedding 模型（或维度），旧向量与新 query 向量不在同一空间 →
检索会静默失效。这里用 `embedding_meta`（单行，id=1）记录「库里向量用的模型/维度」，
`check()` 把当前配置的模型和它对一下；不一致 → 提示需要重建向量。
"""

import os
from datetime import datetime, timezone

from backend import embedding
from backend.database import get_connection, VECTOR_DIMENSION


def current_model():
    """当前使用（将用于新向量）的 embedding 模型名。可用 MKAI_EMBED_MODEL 覆盖。"""
    return os.environ.get("MKAI_EMBED_MODEL", "").strip() or embedding.MODEL_NAME


def get_meta():
    """读 embedding_meta 单行；表不存在/空 → None。"""
    try:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT model, dim, updated_at FROM embedding_meta WHERE id = 1"
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if row is None:
        return None
    return {"model": row["model"], "dim": row["dim"], "updated_at": row["updated_at"]}


def set_meta(model=None, dim=None):
    """写 embedding_meta（upsert 单行），返回写入的 {model, dim, updated_at}。"""
    model = model or current_model()
    dim = int(dim or VECTOR_DIMENSION)
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        row = conn.execute("SELECT id FROM embedding_meta WHERE id = 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO embedding_meta (id, model, dim, updated_at) VALUES (1, ?, ?, ?)",
                (model, dim, now),
            )
        else:
            conn.execute(
                "UPDATE embedding_meta SET model = ?, dim = ?, updated_at = ? WHERE id = 1",
                (model, dim, now),
            )
        conn.commit()
    finally:
        conn.close()
    return {"model": model, "dim": dim, "updated_at": now}


def check():
    """对比当前 embedding 配置 vs 库里元数据。

    返回 {"current": {"model","dim"}, "meta": {...}|None, "match": bool, "message": str}
    """
    cur = {"model": current_model(), "dim": VECTOR_DIMENSION}
    meta = get_meta()
    if meta is None:
        return {"current": cur, "meta": None, "match": True,
                "message": "尚未记录 embedding 模型元数据（可调用 /db/reindex-vectors 或重启迁移）"}
    match = (meta.get("model") == cur["model"]
             and int(meta.get("dim") or 0) == int(cur["dim"]))
    if match:
        return {"current": cur, "meta": meta, "match": True, "message": "embedding 模型一致"}
    return {
        "current": cur, "meta": meta, "match": False,
        "message": f"embedding 模型不一致：当前配置 {cur['model']}（{cur['dim']} 维）"
                   f" vs 库里向量 {meta.get('model')}（{meta.get('dim')} 维）→ 需要重建向量",
    }


def ensure_meta():
    """没有元数据时写入当前模型（迁移已建好单行；这里兜底）。返回 meta dict。"""
    meta = get_meta()
    if meta is None:
        return set_meta()
    return meta
