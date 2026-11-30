# 导入 requests 库，用来发送 http 请求，和 Ollama 通信
import requests
# Ollama 对话接口地址，本地默认端口 11434
OLLAMA_CHAT_URL = "http://localhost:11434/api/chat"
# 指定使用的模型名称，要和 ollama pull 拉取的名字一致
CHAT_MODEL = "qwen3:8b"
def chat_with_llm(prompt: str) -> str:
    """
    调用 Ollama 本地对话模型生成回答
    参数 prompt：用户提问的文字
    返回：模型输出的回答字符串
    """
    # 发送 POST 请求给 Ollama
    response = requests.post(
        OLLAMA_CHAT_URL,   # 请求地址
        json={             # 请求体，自动转成 json
            "model": CHAT_MODEL,
            "messages": [
                {
                    "role": "user",   # 消息角色：用户
                    "content": prompt # 用户提问内容
                }
            ],
            "stream": False,  # 关闭流式输出，一次性返回完整结果
            "options": {
                "temperature": 0.2  # 温度，越低回答越稳定、确定性强
            }
        },
        timeout=180  # 超时时间，最多等待 180 秒
    )
    # 如果 http 状态码是 4xx、5xx，直接抛出异常
    response.raise_for_status()
    # 把返回的 json 字符串转为 Python 字典
    data = response.json()
    # 取出模型返回的回答内容并返回
    return data["message"]["content"]
# 直接运行这个文件时执行下面测试代码
if __name__ == "__main__":
    answer = chat_with_llm(
        "请用中文解释什么是 RAG，并举一个简单例子。"
    )
    print("模型回答：")
    print(answer)
