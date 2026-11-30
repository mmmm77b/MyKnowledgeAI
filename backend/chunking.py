def split_text(text, chunk_size=300, overlap=50):
    """
    将文本切分成多个片段

    chunk_size：每个片段的最大字符数
    overlap：相邻片段重叠的字符数
    """
    print("收到的文本长度：", len(text))
    print("收到的文本内容：", repr(text[:100]))
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap 必须大于等于 0 且小于 chunk_size")
    chunks = []
    print("开始切片，chunk_size：", chunk_size)
    start = 0

    while start < len(text):
        end = start + chunk_size

        chunk = text[start:end].strip()

        if chunk:
            chunks.append(chunk)

        start += chunk_size - overlap

    return chunks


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
