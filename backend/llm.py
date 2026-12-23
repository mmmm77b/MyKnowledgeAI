# 导入 requests 库，用来发送 http 请求，和 Ollama 通信
import base64
import json
import os
from pathlib import Path

import requests

# Ollama 地址：默认本地 11434；Docker 里用 OLLAMA_HOST=http://host.docker.internal:11434
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
# Ollama 对话接口地址，本地默认端口 11434
OLLAMA_CHAT_URL = OLLAMA_HOST + "/api/chat"
# 指定使用的模型名称，要和 ollama pull 拉取的名字一致
CHAT_MODEL = "qwen3:8b"
# 让模型常驻，避免每次冷启动（实测卸载后首次调用要 20 秒以上）
KEEP_ALIVE = "24h"

# 配置文件（设置页改的外部模型配置；环境变量优先于文件）
from backend.database import DATA_DIR
CONFIG_PATH = DATA_DIR / "llm_config.json"


# ---------------------------------------------------------------- 多模型接入
# 默认走 Ollama（本地）。设了 MKAI_LLM_BASE_URL → 走 OpenAI 兼容的
# /chat/completions 接口（任何兼容服务：OpenAI、DeepSeek、vLLM、LM Studio、
# Ollama 的 /v1 等 —— 也就是 LiteLLM 那一套）。
#   MKAI_LLM_BASE_URL = https://api.deepseek.com/v1
#   MKAI_LLM_API_KEY  = sk-...
#   MKAI_LLM_MODEL    = deepseek-chat
# 没设 MKAI_LLM_BASE_URL → 还是原来的 Ollama。embedding 仍走 Ollama bge-m3。

def _openai_base_url():
    v = os.environ.get("MKAI_LLM_BASE_URL", "").strip().rstrip("/")
    if v:
        return v
    return _load_config().get("base_url", "").strip().rstrip("/")


def _openai_model():
    v = os.environ.get("MKAI_LLM_MODEL", "").strip()
    if v:
        return v
    return _load_config().get("model", "").strip() or CHAT_MODEL


def _openai_api_key():
    v = os.environ.get("MKAI_LLM_API_KEY", "").strip()
    if v:
        return v
    return _load_config().get("api_key", "").strip()


def _load_config():
    """data/llm_config.json（设置页写的配置）。没有/读坏 → 空 dict。"""
    try:
        if CONFIG_PATH.exists():
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def save_config(cfg: dict):
    """写配置文件（设置页保存用）。"""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")


def _openai_headers():
    headers = {"Content-Type": "application/json"}
    key = _openai_api_key()
    if key:
        headers["Authorization"] = "Bearer " + key
    return headers


def _openai_chat(messages, timeout=300) -> str:
    response = requests.post(
        _openai_base_url() + "/chat/completions",
        headers=_openai_headers(),
        json={"model": _openai_model(), "messages": messages,
              "temperature": 0.2, "stream": False},
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"]


def _openai_chat_stream(messages):
    """OpenAI 兼容接口的 SSE 流：一行 ``data: {...}``，最后 ``data: [DONE]``。"""
    with requests.post(
        _openai_base_url() + "/chat/completions",
        headers=_openai_headers(),
        json={"model": _openai_model(), "messages": messages,
              "temperature": 0.2, "stream": True},
        stream=True,
        timeout=(15, 300),
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            text = line.decode("utf-8", "ignore").strip()
            if not text.startswith("data:"):
                continue
            payload = text[5:].strip()
            if payload == "[DONE]":
                break
            try:
                data = json.loads(payload)
                delta = data["choices"][0].get("delta") or {}
            except (json.JSONDecodeError, KeyError, IndexError):
                continue
            piece = delta.get("content") or ""
            if piece:
                yield piece


def llm_info():
    """当前 LLM 配置（/llm/info 用）。"""
    if _openai_base_url():
        return {"provider": "openai-compatible", "base_url": _openai_base_url(),
                "model": _openai_model(), "vision": True, "tools": True}
    return {"provider": "ollama", "base_url": OLLAMA_HOST, "model": CHAT_MODEL,
            "vision": False, "tools": True}


# ---------------------------------------------------------------- 图片理解（vision）

def chat_with_vision(prompt, image_bytes, mime="image/png"):
    """图片理解：把图片给模型，按 prompt 描述/回答。

    OpenAI 兼容 → content 里 image_url（base64 data URL）。
    Ollama → /api/chat 的 images 字段（需要装了视觉模型，如 qwen2.5vl / llava）。
    """
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    if _openai_base_url():
        messages = [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]}]
        return _openai_chat(messages)

    payload = {
        "model": CHAT_MODEL,
        "messages": [{"role": "user", "content": prompt, "images": [b64]}],
        "stream": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"temperature": 0.2},
    }
    response = requests.post(OLLAMA_CHAT_URL, json=payload, timeout=300)
    response.raise_for_status()
    return response.json()["message"]["content"]


# ---------------------------------------------------------------- 工具调用（function calling）

def chat_with_tools(messages, tools):
    """原生 function calling。

    返回 {"tool_calls": [{"name", "arguments"}], "content": "模型直接回答的文字"}。
    - 有工具调用 → tool_calls 非空，content 可能是空
    - 模型不调工具直接回答 → tool_calls 为空，content 是最终回答
    调用失败（网络/模型不支持 tools）→ 抛异常，由调用方决定回退。

    tools 形如 [{"type":"function","function":{"name":"search_kb","description":"...",
                  "parameters":{"type":"object","properties":{...}}}}]
    OpenAI 兼容 → tools + tool_choice:auto。
    Ollama → /api/chat 的 tools 字段（qwen3 支持）。
    """
    if _openai_base_url():
        response = requests.post(
            _openai_base_url() + "/chat/completions",
            headers=_openai_headers(),
            json={"model": _openai_model(), "messages": messages,
                  "tools": tools, "tool_choice": "auto", "temperature": 0.2},
            timeout=300,
        )
        response.raise_for_status()
        msg = response.json()["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        out = []
        for c in calls:
            args = {}
            raw_args = (c.get("function") or {}).get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                pass
            out.append({"name": (c.get("function") or {}).get("name", ""), "arguments": args})
        return {"tool_calls": out, "content": msg.get("content") or ""}

    payload = {
        "model": CHAT_MODEL,
        "messages": messages,
        "tools": tools,
        "stream": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"temperature": 0.2},
    }
    response = requests.post(OLLAMA_CHAT_URL, json=payload, timeout=300)
    response.raise_for_status()
    msg = response.json().get("message") or {}
    calls = msg.get("tool_calls") or []
    out = []
    for c in calls:
        fn = c.get("function") or {}
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        out.append({"name": fn.get("name", ""), "arguments": args})
    return {"tool_calls": out, "content": msg.get("content") or ""}


def chat_with_llm(prompt: str, think=None, timeout=None) -> str:
    """
    调用 Ollama 本地对话模型生成回答
    参数 prompt：用户提问的文字
    参数 think：True 开思考模式；False 直接回答；None 用模型默认
    参数 timeout：请求超时秒数；None 用默认 300 秒（短任务如 rerank 可传更小值）
    返回：模型输出的回答字符串
    """
    if _openai_base_url():
        return _openai_chat([{"role": "user", "content": prompt}],
                            timeout=300 if timeout is None else timeout)

    payload = {
        "model": CHAT_MODEL,
        "messages": [
            {
                "role": "user",   # 消息角色：用户
                "content": prompt # 用户提问内容
            }
        ],
        "stream": False,  # 关闭流式输出，一次性返回完整结果
        "keep_alive": KEEP_ALIVE,
        "options": {
            "temperature": 0.2  # 温度，越低回答越稳定、确定性强
        }
    }
    if think is not None:
        payload["think"] = think

    # 发送 POST 请求给 Ollama
    response = requests.post(
        OLLAMA_CHAT_URL,   # 请求地址
        json=payload,      # 请求体，自动转成 json
        timeout=300 if timeout is None else timeout
    )
    # 如果 http 状态码是 4xx、5xx，直接抛出异常
    response.raise_for_status()
    # 把返回的 json 字符串转为 Python 字典
    data = response.json()
    # 取出模型返回的回答内容并返回
    return data["message"]["content"]


def chat_with_messages(messages: list, think=None) -> str:
    """多轮消息对话（Agent / 多轮问答用）。

    messages：完整的消息列表，形如
        [{"role": "system", "content": "..."},
         {"role": "user", "content": "..."},
         {"role": "assistant", "content": "..."}]

    预留：以后接 LangGraph / function calling 也复用这个入口。
    """
    if _openai_base_url():
        return _openai_chat(messages)

    payload = {
        "model": CHAT_MODEL,
        "messages": messages,
        "stream": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"temperature": 0.2},
    }
    if think is not None:
        payload["think"] = think

    response = requests.post(OLLAMA_CHAT_URL, json=payload, timeout=300)
    response.raise_for_status()
    data = response.json()
    return data["message"]["content"]


def chat_with_llm_stream(prompt: str, think=None):
    """流式生成：边生成边 yield 文本片段。

    Ollama 的 stream 模式返回 NDJSON，一行一个 JSON。
    这样前端能在 1 秒内看到第一个字，而不是干等 10 多秒。

    think=False 很重要：qwen3:8b 默认会先吐 600 多个思考 token，
    实测首字要 8.2 秒；关掉之后 2.2 秒就能出正文。
    """
    if _openai_base_url():
        yield from _openai_chat_stream([{"role": "user", "content": prompt}])
        return

    payload = {
        "model": CHAT_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "keep_alive": KEEP_ALIVE,
        "options": {"temperature": 0.2},
    }
    if think is not None:
        payload["think"] = think

    with requests.post(
        OLLAMA_CHAT_URL,
        json=payload,
        stream=True,
        timeout=(15, 300),   # (连接超时, 读取超时)
    ) as response:
        response.raise_for_status()

        for line in response.iter_lines():
            if not line:
                continue
            try:
                data = json.loads(line.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue

            if data.get("error"):
                raise RuntimeError(str(data["error"]))

            piece = (data.get("message") or {}).get("content") or ""
            if piece:
                yield piece

            if data.get("done"):
                break


# 直接运行这个文件时执行下面测试代码
if __name__ == "__main__":
    answer = chat_with_llm(
        "请用中文解释什么是 RAG，并举一个简单例子。"
    )
    print("模型回答：")
    print(answer)
