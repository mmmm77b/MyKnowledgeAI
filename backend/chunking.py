def split_text(text, chunk_size=300, overlap=50):
    """
    将文本切分成多个片段

    chunk_size：每个片段的最大字符数
    overlap：相邻片段重叠的字符数
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap 必须大于等于 0 且小于 chunk_size")
    chunks = []
    start = 0

    while start < len(text):
        end = start + chunk_size

        chunk = text[start:end].strip()

        if chunk:
            chunks.append(chunk)

        start += chunk_size - overlap

    return chunks


import re

try:
    import numpy as np
    from chonkie import CharacterTokenizer, SemanticChunker
    from chonkie.embeddings import BaseEmbeddings
except Exception:  # 未安装 chonkie 时退回自研语义分块
    np = None
    CharacterTokenizer = SemanticChunker = BaseEmbeddings = None

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])|\n+")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+\S")


def _is_heading_line(line):
    """Markdown 标题行（# 开头）；作为结构切片的强边界。"""
    return bool(_HEADING_RE.match(line or ""))


def split_text_structured(text, chunk_size=300, overlap=50):
    """结构切片：按标题/段落优先聚合，超长块回退定长切（零模型负载）。

    - 以换行为段落边界；Markdown 标题（# 开头）必定另起一块
    - 普通段落尽量合并到 chunk_size 以内，不在段落中间硬切
    - 单个段落超过 chunk_size → 用 split_text 定长切并保留 overlap
    - 单行纯文本（没有段落/标题结构）→ 与 split_text 结果完全一致
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap 必须大于等于 0 且小于 chunk_size")
    if not text:
        return []
    blocks = [line.strip() for line in text.splitlines()]
    blocks = [block for block in blocks if block]
    if not blocks:
        return []
    if len(blocks) == 1:
        return split_text(blocks[0], chunk_size=chunk_size, overlap=overlap)

    chunks = []
    current = ""

    def flush():
        nonlocal current
        if current:
            chunks.append(current)
            current = ""

    for block in blocks:
        if _is_heading_line(block):
            flush()
            if len(block) <= chunk_size:
                current = block
            else:
                chunks.extend(
                    split_text(block, chunk_size=chunk_size, overlap=overlap)
                )
            continue
        if len(block) > chunk_size:
            flush()
            pieces = split_text(block, chunk_size=chunk_size, overlap=overlap)
            if pieces:
                chunks.extend(pieces[:-1])
                if len(pieces[-1]) < chunk_size:
                    current = pieces[-1]
                else:
                    chunks.append(pieces[-1])
            continue
        if not current:
            current = block
        elif len(current) + 1 + len(block) <= chunk_size:
            current = current + "\n" + block
        else:
            flush()
            current = block
    flush()
    return chunks


def _split_sentences(text):
    """按句末标点 / 换行切句子。"""
    parts = _SENTENCE_SPLIT_RE.split(text or "")
    return [p.strip() for p in parts if p and p.strip()]


def _split_text_semantic_fallback(text, max_chars=500, threshold=0.45):
    """语义分块：先按句子切，再用 embedding 余弦相似度找「话题断点」。

    - 相邻句子相似度 < threshold → 在这里切一刀
    - 一个块超过 max_chars → 强制切
    - 句子太少（<=1）→ 退回 split_text 定长切
    - 单句本来就超 max_chars → 再用 split_text 兜底切

    用 embedding 找边界比定长切更贴话题，但要多花一次 embedding 调用；
    所以用 MKAI_SEMANTIC_CHUNK=1 开（默认还是定长 300/50）。
    """
    from backend.embedding import get_embeddings
    from backend.similarity import cosine_similarity

    sentences = _split_sentences(text)
    if len(sentences) <= 1:
        return split_text(text, chunk_size=max_chars, overlap=0)

    vectors = get_embeddings(sentences)

    chunks = []
    current = [sentences[0]]
    current_len = len(sentences[0])

    for i in range(1, len(sentences)):
        s = sentences[i]
        sim = cosine_similarity(vectors[i - 1], vectors[i])
        if sim < threshold or current_len + len(s) > max_chars:
            chunks.append("".join(current))
            current = [s]
            current_len = len(s)
        else:
            current.append(s)
            current_len += len(s)

    if current:
        chunks.append("".join(current))

    out = []
    for c in chunks:
        if len(c) > max_chars:
            out.extend(split_text(c, chunk_size=max_chars, overlap=0))
        elif c.strip():
            out.append(c.strip())
    return out


def _chonkie_semantic(text, max_chars, threshold):
    """用 chonkie SemanticChunker（开源库）做语义分块；embedding 复用 bge-m3。"""
    from backend.embedding import get_embeddings

    class _OllamaEmbeddings(BaseEmbeddings):
        @property
        def dimension(self):
            return 1024

        def embed(self, text):
            return np.asarray(get_embeddings([text])[0], dtype=np.float32)

        def embed_batch(self, texts):
            return [np.asarray(v, dtype=np.float32) for v in get_embeddings(list(texts))]

        def get_tokenizer(self):
            return CharacterTokenizer()

    chunker = SemanticChunker(
        embedding_model=_OllamaEmbeddings(),
        threshold=threshold,
        chunk_size=max_chars,
        similarity_window=1,
        min_characters_per_sentence=1,
        delim=["。", "！", "？", "!", "?", "；", ";", "\n"],
        filter_window=3,
        filter_polyorder=2,
    )
    chunks = [c.text for c in chunker.chunk(text) if c.text.strip()]
    out = []
    for c in chunks:
        if len(c) > max_chars:
            out.extend(split_text(c, chunk_size=max_chars, overlap=0))
        elif c.strip():
            out.append(c.strip())
    return out


def split_text_semantic(text, max_chars=500, threshold=0.45):
    """语义分块：优先 chonkie SemanticChunker（开源库），失败/单句回退自研。"""
    if SemanticChunker is None:
        return _split_text_semantic_fallback(text, max_chars=max_chars, threshold=threshold)
    sentences = _split_sentences(text)
    if len(sentences) <= 1:
        return split_text(text, chunk_size=max_chars, overlap=0)
    try:
        if not (0 < threshold < 1):
            raise ValueError("threshold must be between 0 and 1")
        return _chonkie_semantic(text, max_chars=max_chars, threshold=threshold)
    except Exception:
        return _split_text_semantic_fallback(text, max_chars=max_chars, threshold=threshold)


if __name__ == "__main__":
    text = """
    人工智能正在改变我们的生活。
    机器学习是人工智能的重要分支。
    深度学习通过多层神经网络学习复杂特征。
    RAG技术可以让大语言模型检索外部知识。
    """

    result = split_text(text, chunk_size=30, overlap=5)

    for index, chunk in enumerate(result, start=1):
        print(f"\nChunk {index}:")
        print(chunk)
