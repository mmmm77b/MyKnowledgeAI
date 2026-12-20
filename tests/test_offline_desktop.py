"""离线降级 + 数据目录 + sources 默认配置 的测试（桌面端依赖这些行为）。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend import database
from backend.main import app


def _mk_doc(conn, doc_id=1, filename="d.txt"):
    if not conn.execute("SELECT id FROM documents WHERE id = ?", (doc_id,)).fetchone():
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (?, ?, ?)",
                     (doc_id, filename, "body"))


# ---- 离线：检索降级为关键词 ----

def test_hybrid_search_offline_falls_back_to_keyword(test_db, monkeypatch):
    from backend import hybrid_search
    conn = database.get_connection()
    try:
        _mk_doc(conn)
        conn.execute("INSERT INTO chunks (document_id, chunk_index, content) "
                     "VALUES (1, 0, 'RAG 检索增强生成 向量数据库')")
        conn.commit()
    finally:
        conn.close()

    def boom(*a, **k):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(hybrid_search, "vector_search", boom)
    results = hybrid_search.hybrid_search("RAG", top_k=2, use_rerank=False)
    assert results
    assert "RAG" in results[0]["content"]


# ---- 离线：问答降级为检索结果直出 ----

def test_answer_question_offline_returns_snippets(monkeypatch):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "hybrid_search", lambda **kw: [
        {"chunk_id": 1, "document_id": 1, "chunk_index": 0, "content": "RAG 是检索增强生成", "score": 0.9}
    ])

    def boom(*a, **k):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(rag_sevice, "chat_with_llm", boom)
    out = rag_sevice.answer_question("什么是 RAG")
    assert "RAG 是检索增强生成" in out["answer"]
    assert "Ollama" in out["answer"]
    assert out["sources"]


def test_stream_offline_yields_snippets(monkeypatch):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "hybrid_search", lambda **kw: [
        {"chunk_id": 1, "document_id": 1, "chunk_index": 0, "content": "RAG 是检索增强生成", "score": 0.9}
    ])

    def boom(*a, **k):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(rag_sevice, "chat_with_llm_stream", boom)
    events = list(rag_sevice.answer_question_stream("什么是 RAG"))
    types = [e["type"] for e in events]
    assert types[0] == "sources"
    assert any(e["type"] == "token" and "RAG 是检索增强生成" in e["text"] for e in events)
    assert types[-1] == "done"


# ---- 离线：入库不依赖 embedding ----

def test_save_chunks_offline_stores_text_without_embedding(test_db, monkeypatch):
    from backend import chunk_service
    conn = database.get_connection()
    try:
        _mk_doc(conn)
        conn.commit()
    finally:
        conn.close()

    def boom(texts):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(chunk_service, "get_embeddings", boom)
    total = chunk_service.save_document_chunks(1, "离线也能入库的文本内容。" * 30)
    assert total > 0

    conn = database.get_connection()
    try:
        rows = conn.execute("SELECT content, embedding FROM chunks WHERE document_id=1").fetchall()
        assert len(rows) == total
        assert all(r["embedding"] is None for r in rows)
        # FTS 关键词索引仍然写入了
        n_fts = conn.execute(
            "SELECT COUNT(*) FROM chunks_fts WHERE chunk_id IN "
            "(SELECT id FROM chunks WHERE document_id=1)").fetchone()[0]
        assert n_fts == total
    finally:
        conn.close()


# ---- 数据目录可被 MKAI_DATA_DIR 覆盖 ----

def test_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("MKAI_DATA_DIR", str(tmp_path))
    assert database.data_dir() == tmp_path
    monkeypatch.delenv("MKAI_DATA_DIR", raising=False)
    assert database.data_dir() == database.BASE_DIR / "data"


# ---- sources 配置缺失 → 默认配置 ----

def test_sources_config_default_when_missing(monkeypatch, tmp_path):
    from backend import sources_config
    monkeypatch.setattr(sources_config, "CONFIG_PATH", tmp_path / "sources.json")
    monkeypatch.setattr(sources_config, "BACKUP_PATH", tmp_path / "sources.json.bak")
    cfg = sources_config.load()
    assert cfg["sources"]            # 默认给一个可用的源（validate 要求至少一个）
    assert "settings" in cfg
    assert (tmp_path / "sources.json").exists()
    sources_config.validate(cfg)     # 默认配置必须能过校验


def test_cors_allows_local_any_port():
    """Electron 前端跑在本机随机端口 → CORS 要放行 127.0.0.1/localhost 任意端口。"""
    with TestClient(app) as client:
        r = client.get("/health", headers={"Origin": "http://127.0.0.1:47123"})
        assert r.status_code == 200
        assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:47123"
