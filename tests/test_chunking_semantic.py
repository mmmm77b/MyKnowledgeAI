"""语义分块（split_text_semantic）的测试。embedding 用假向量 monkeypatch，不联网。"""

from backend import chunking


def _fake_vec(tag):
    v = [0.0, 0.0, 0.0]
    v[tag] = 1.0
    return v


def test_split_sentences():
    assert chunking._split_sentences("甲。乙！丙？\n丁") == ["甲。", "乙！", "丙？", "丁"]


def test_semantic_groups_similar_sentences(monkeypatch):
    text = "苹果很甜。香蕉很黄。今天天气不错。明天会下雨。"
    vectors = {
        "苹果很甜。": _fake_vec(0),
        "香蕉很黄。": _fake_vec(0),
        "今天天气不错。": _fake_vec(1),
        "明天会下雨。": _fake_vec(1),
    }

    def fake_embeddings(texts):
        return [vectors[t] for t in texts]

    monkeypatch.setattr("backend.embedding.get_embeddings", fake_embeddings)

    chunks = chunking.split_text_semantic(text)

    assert chunks == ["苹果很甜。香蕉很黄。", "今天天气不错。明天会下雨。"]


def test_semantic_fallback_single_sentence(monkeypatch):
    text = "只有一句话没有标点结尾"
    monkeypatch.setattr("backend.embedding.get_embeddings",
                        lambda texts: [_fake_vec(0) for _ in texts])
    chunks = chunking.split_text_semantic(text)
    assert chunks == chunking.split_text(text)


def test_semantic_long_chunk_is_split_by_length(monkeypatch):
    text = "长" * 600 + "。"
    monkeypatch.setattr("backend.embedding.get_embeddings",
                        lambda texts: [_fake_vec(0) for _ in texts])
    chunks = chunking.split_text_semantic(text, max_chars=200)
    assert all(len(c) <= 200 for c in chunks)
    assert len(chunks) >= 3


def test_chunk_service_uses_semantic_when_env(test_db, monkeypatch):
    """MKAI_SEMANTIC_CHUNK=1 → chunk_service 走语义分块（不是定长）。"""
    from backend import chunk_service

    def fake_embeddings(texts):
        out = []
        for t in texts:
            if "苹果" in t or "香蕉" in t:
                out.append([1.0, 0.0, 0.0] + [0.0] * 1021)
            else:
                out.append([0.0, 1.0, 0.0] + [0.0] * 1021)
        return out

    monkeypatch.setattr(chunk_service, "get_embeddings", fake_embeddings)
    monkeypatch.setattr("backend.embedding.get_embeddings", fake_embeddings)
    monkeypatch.setenv("MKAI_SEMANTIC_CHUNK", "1")

    conn = chunk_service.get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.commit()
    finally:
        conn.close()

    total = chunk_service.save_document_chunks(1, "苹果很甜。香蕉很黄。今天天气不错。明天会下雨。")
    assert total == 2   # 定长切的话只有 1 块（全文 < 300 字）

    conn = chunk_service.get_connection()
    try:
        rows = conn.execute(
            "SELECT content FROM chunks WHERE document_id=1 ORDER BY chunk_index"
        ).fetchall()
        assert [r["content"] for r in rows] == [
            "苹果很甜。香蕉很黄。", "今天天气不错。明天会下雨。"]
    finally:
        conn.close()


def test_chunk_service_default_is_fixed_length(test_db, monkeypatch):
    """没设 MKAI_SEMANTIC_CHUNK → 还是定长切（老行为）。"""
    from backend import chunk_service, app_settings

    monkeypatch.delenv("MKAI_SEMANTIC_CHUNK", raising=False)
    monkeypatch.setattr(app_settings, "semantic_chunk", lambda: False)
    monkeypatch.setattr(chunk_service, "get_embeddings",
                        lambda texts: [[0.0] * 1024 for _ in texts])

    conn = chunk_service.get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.commit()
    finally:
        conn.close()

    text = "苹果很甜。香蕉很黄。" * 30
    total = chunk_service.save_document_chunks(1, text)
    assert total == len(chunking.split_text(text))


def test_chunk_service_reads_semantic_chunk_from_settings_file(test_db, tmp_path, monkeypatch):
    """设置页文件 semantic_chunk=true 也生效（修复只读 env 的 bug）。"""
    from backend import chunk_service, app_settings

    monkeypatch.delenv("MKAI_SEMANTIC_CHUNK", raising=False)
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    app_settings.save({"semantic_chunk": True})

    def fake_embeddings(texts):
        out = []
        for t in texts:
            if "苹果" in t:
                out.append([1.0, 0.0, 0.0] + [0.0] * 1021)
            else:
                out.append([0.0, 1.0, 0.0] + [0.0] * 1021)
        return out

    monkeypatch.setattr(chunk_service, "get_embeddings", fake_embeddings)
    monkeypatch.setattr("backend.embedding.get_embeddings", fake_embeddings)

    conn = chunk_service.get_connection()
    try:
        conn.execute("INSERT INTO documents (id, filename, content) VALUES (1, 'd.txt', 'body')")
        conn.commit()
    finally:
        conn.close()

    # 语义分块切 2 块；定长只有 1 块（全文 < 300 字）
    total = chunk_service.save_document_chunks(1, "苹果很甜。香蕉很黄。今天天气不错。明天会下雨。")
    assert total == 2
