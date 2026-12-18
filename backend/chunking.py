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

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])|\n+")


def _split_sentences(text):
    """按句末标点 / 换行切句子。"""
    parts = _SENTENCE_SPLIT_RE.split(text or "")
    return [p.strip() for p in parts if p and p.strip()]


def split_text_semantic(text, max_chars=500, threshold=0.45):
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
