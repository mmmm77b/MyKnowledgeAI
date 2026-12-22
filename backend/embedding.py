"""Ollama 向量化封装。

两个关键点（都是实测出来的）：
1. 批量比逐条快得多：8 条一批 2.3 秒，逐条要 8×2.1=17 秒
2. 模型空闲 5 分钟会被 Ollama 卸载，下次首次调用要 20 秒以上，
   所以统一带 keep_alive 让它常驻（代价约 700MB 显存）
"""

import os

import requests

# 和 llm.py 用同一个 OLLAMA_HOST 环境变量（Docker 里指向宿主机）
_OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_URL = _OLLAMA_HOST + "/api/embed"
MODEL_NAME = "bge-m3"
EMBED_DIM = 1024


def model_name():
    """当前 embedding 模型名：env MKAI_EMBED_MODEL 可覆盖（换模型需重建向量）。"""
    return os.environ.get("MKAI_EMBED_MODEL", "").strip() or MODEL_NAME

# 让模型常驻 24 小时，避免冷启动的 20 秒惩罚
KEEP_ALIVE = "24h"

# 一次请求塞多少条。实测 8 条约 2.3 秒，16 条仍远好于逐条
BATCH_SIZE = 16


def get_embeddings(texts):
    """批量把文本转成向量，返回和输入等长的列表。"""
    texts = list(texts)
    if not texts:
        return []

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": model_name(),
            "input": texts,
            "keep_alive": KEEP_ALIVE,
        },
        timeout=300,
    )
    response.raise_for_status()
    return response.json()["embeddings"]


def get_embedding(text):
    """单条转换。保留这个接口，调用方不用改。"""
    return get_embeddings([text])[0]


if __name__ == "__main__":
    import time

    sample = ["人工智能正在改变我们的生活", "RAG 用检索增强生成"]
    start = time.perf_counter()
    vectors = get_embeddings(sample)
    print(f"批量 {len(sample)} 条耗时 {(time.perf_counter()-start)*1000:.0f} ms")
    print("维度：", len(vectors[0]))
    print("前 5 个数：", vectors[0][:5])
