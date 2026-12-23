"""结构切片（split_text_structured）与统一 HTML 解析（feeds/doc_parse 共用提取器）。

不调用 embedding / 模型，全部离线可跑。
"""

import pytest

from backend import chunking, chunk_service, doc_parse, feeds


def test_structured_chunking_keeps_headings_with_paragraphs():
    text = (
        "# RAG 入门\n"
        "检索增强生成通过先检索资料再生成答案。\n"
        "它可以减少模型编造。\n"
        "## 切片策略\n"
        "先按标题和段落聚合。\n"
        "超长段落再回退定长切分。\n"
    )
    chunks = chunking.split_text_structured(text, chunk_size=60, overlap=0)

    assert len(chunks) == 2
    assert chunks[0].startswith("# RAG 入门\n")
    assert "检索增强生成" in chunks[0] and "减少模型编造" in chunks[0]
    assert chunks[1].startswith("## 切片策略\n")
    assert "回退定长切分" in chunks[1]
    assert all(len(chunk) <= 60 for chunk in chunks)


def test_structured_chunking_groups_paragraphs_without_mid_split():
    text = "\n".join(f"第{i}段内容" + "甲" * 20 for i in range(1, 6))
    chunks = chunking.split_text_structured(text, chunk_size=80, overlap=0)

    assert len(chunks) >= 2
    for chunk in chunks:
        assert len(chunk) <= 80
        # 每行都是完整段落，没有在段落中间硬切
        for line in chunk.splitlines():
            assert line.startswith("第") and line.endswith("甲") and len(line) == 25
    joined = "".join(chunks)
    for i in range(1, 6):
        assert f"第{i}段内容" in joined


def test_structured_chunking_long_paragraph_falls_back_to_fixed_split():
    long_para = "超长段落" + "乙" * 200
    text = "开头段落。\n" + long_para + "\n结尾段落。"
    chunks = chunking.split_text_structured(text, chunk_size=50, overlap=10)

    assert all(len(chunk) <= 50 for chunk in chunks)
    assert chunks[0] == "开头段落。"
    assert chunks[-1].endswith("结尾段落。")
    long_pieces = chunking.split_text(long_para, chunk_size=50, overlap=10)
    assert len(long_pieces) >= 4
    assert any("乙" in chunk for chunk in chunks)
    assert any(chunk.startswith("超长段落") for chunk in chunks)


def test_structured_chunking_plain_text_matches_fixed_split():
    text = "苹果很甜。香蕉很黄。" * 30
    assert chunking.split_text_structured(text) == chunking.split_text(text)
    assert chunking.split_text_structured("") == []
    assert chunking.split_text_structured("   \n\n  ") == []


@pytest.mark.parametrize("size,overlap", [(0, 0), (4, -1), (4, 4)])
def test_structured_chunking_rejects_invalid_sizes(size, overlap):
    with pytest.raises(ValueError):
        chunking.split_text_structured("第一段\n第二段", chunk_size=size, overlap=overlap)


def test_chunk_service_default_uses_structure_chunking(test_db, monkeypatch):
    from backend import app_settings

    monkeypatch.delenv("MKAI_SEMANTIC_CHUNK", raising=False)
    monkeypatch.setattr(app_settings, "semantic_chunk", lambda: False)
    monkeypatch.setattr(
        chunk_service, "get_embeddings",
        lambda texts: [[0.0] * 1024 for _ in texts],
    )

    conn = chunk_service.get_connection()
    try:
        conn.execute(
            "INSERT INTO documents (id, filename, content) VALUES (1, 'd.md', 'body')"
        )
        conn.commit()
    finally:
        conn.close()

    text = "# 第一节\n" + "甲" * 120 + "\n# 第二节\n" + "乙" * 120
    total = chunk_service.save_document_chunks(1, text)

    conn = chunk_service.get_connection()
    try:
        rows = conn.execute(
            "SELECT content FROM chunks WHERE document_id = 1 ORDER BY chunk_index"
        ).fetchall()
    finally:
        conn.close()
    assert total == 2
    assert [row["content"] for row in rows] == [
        "# 第一节\n" + "甲" * 120,
        "# 第二节\n" + "乙" * 120,
    ]


def test_html_extractor_is_unified_between_feeds_and_doc_parse():
    html = """<html><head><title>统一标题</title><style>.x { color: red; }</style></head>
<body>
  <nav>导航噪音</nav>
  <aside>侧栏噪音</aside>
  <form>表单噪音</form>
  <template>模板噪音</template>
  <h1>一级标题</h1>
  <p>第一段<br/>续行</p>
  <p>第二段</p>
  <script>evilToken()</script>
</body></html>"""

    plain = feeds.html_to_text(html)
    for noise in ("导航噪音", "侧栏噪音", "表单噪音", "模板噪音", "evilToken", "color: red"):
        assert noise not in plain
    assert "第一段" in plain and "续行" in plain and "第二段" in plain

    out = doc_parse.extract_text("page.html", html.encode("utf-8"))
    lines = out.splitlines()
    assert lines[0] == "统一标题"
    assert "一级标题" in out
    assert "第一段" in out and "续行" in out and "第二段" in out
    for noise in ("导航噪音", "侧栏噪音", "表单噪音", "模板噪音", "evilToken", "color: red"):
        assert noise not in out

    # 旧的重复解析器已合并：feeds._TextExtractor 是唯一实现
    assert hasattr(feeds, "_TextExtractor")
    assert not hasattr(doc_parse, "_HTMLTextExtractor")
