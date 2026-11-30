import math


def cosine_similarity(vector_a, vector_b):
    """计算两个向量的余弦相似度"""

    if len(vector_a) != len(vector_b):
        raise ValueError("两个向量的维度必须相同")

    dot_product = sum(
        a * b for a, b in zip(vector_a, vector_b)
    )

    norm_a = math.sqrt(sum(a * a for a in vector_a))
    norm_b = math.sqrt(sum(b * b for b in vector_b))

    if norm_a == 0 or norm_b == 0:
        return 0.0

    return dot_product / (norm_a * norm_b)


if __name__ == "__main__":
    a = [1, 0, 0]
    b = [1, 0, 0]
    c = [0, 1, 0]

    print("相同方向：", cosine_similarity(a, b))
    print("不同方向：", cosine_similarity(a, c))
