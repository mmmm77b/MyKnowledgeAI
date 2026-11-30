import requests
OLLAMA_URL = "http://localhost:11434/api/embed"
MODEL_NAME = "bge-m3"
def get_embedding(text: str):
    """调用 Ollama，将文本转换为向量"""
    response = requests.post(
        OLLAMA_URL,
        json={
            "model": MODEL_NAME,
            "input": text
        },
        timeout=120
    )
    response.raise_for_status()
    data = response.json()
    return data["embeddings"][0]
if __name__ == "__main__":
    text = "人工智能正在改变我们的生活"
    vector = get_embedding(text)
    print("向量生成成功！")
    print("向量维度：", len(vector))
    print("向量前5个数：", vector[:5])
