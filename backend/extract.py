"""正文抽取：多后端 + 自动降级。

顺序：
1. local —— 标准库直接抓，最快、零依赖
2. jina  —— 第三方渲染服务，需要 JINA_API_KEY；请求从对方服务器发出，
            能绕开本机 IP 被拦和验证码这类问题

两个都失败就抛 ExtractFailed，由前端弹"粘贴正文"兜底。
这和采集源那边的"适配器链 + 自动切换"是同一个思路。
"""

import os

import requests

from backend import feeds
from backend.feeds import validate_url  # SSRF 校验（实现放 feeds，避免循环 import；这里 re-export 兼容旧调用）

JINA_ENDPOINT = "https://r.jina.ai/"
MIN_TEXT_LENGTH = 80


class ExtractFailed(Exception):
    """正文抽取失败。reason 是给用户看的原因。"""

    def __init__(self, message, reason=""):
        super().__init__(message)
        self.reason = reason or message


def jina_available():
    return bool(os.environ.get("JINA_API_KEY", "").strip())


def extract_local(url, fallback=""):
    """本地抓取：带 Referer 重试两次，失败退回 RSS 摘要。

    返回 (text, error)。
    """
    from urllib.parse import urlparse

    parsed = urlparse(url)
    referer = f"{parsed.scheme}://{parsed.netloc}/" if parsed.netloc else None

    text = ""
    last_error = ""
    for attempt in range(2):
        try:
            response = feeds.http_get(url, timeout=12, referer=referer)
            raw_html = response.text
            # 先尝试轻量 readability 正文提取；提取失败/太短才回退整页纯文本
            text = feeds.html_to_main_text(raw_html)
            if len(text) >= MIN_TEXT_LENGTH:
                return text, ""
            fallback_text = feeds.html_to_text(raw_html)
            if len(fallback_text) > len(text):
                text = fallback_text
            if len(text) >= 200:
                return text, ""
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt == 0:
            import time

            time.sleep(1.0)

    if fallback and len(fallback) > len(text):
        text = fallback
    return text or "", last_error


def extract_jina(url, fallback=""):
    """走 Jina Reader，返回 Markdown 文本。"""
    key = os.environ.get("JINA_API_KEY", "").strip()
    if not key:
        raise ExtractFailed("未配置 JINA_API_KEY")

    response = requests.get(
        JINA_ENDPOINT + url,
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "text/plain",
            "User-Agent": "MyKnowledgeAI/0.1",
        },
        timeout=90,
    )
    if response.status_code == 401:
        raise ExtractFailed("Jina 认证失败，检查 JINA_API_KEY 是否有效")
    response.raise_for_status()

    text = response.text.strip()
    if len(text) < MIN_TEXT_LENGTH:
        raise ExtractFailed("Jina 返回内容太短")
    return text


def extract_article(url, fallback=""):
    """按后端链依次尝试，返回 (text, backend)。

    入口先做 SSRF 校验（只许 http/https、拒内网地址），
    防止被诱导去抓本机/内网/云元数据地址。
    全都失败时抛 ExtractFailed，reason 里带上每个后端的原因。
    """
    ok, reason = validate_url(url)
    if not ok:
        raise ExtractFailed("正文抽取失败", reason)

    errors = []

    text, error = extract_local(url, fallback)
    if len(text) >= MIN_TEXT_LENGTH:
        return text, "local"
    if error:
        errors.append(f"本地抓取: {error[:100]}")

    if jina_available():
        try:
            return extract_jina(url, fallback), "jina"
        except Exception as exc:
            errors.append(f"Jina: {str(exc)[:100]}")

    if errors:
        reason = "自动抓取失败：" + " ｜ ".join(errors)
    else:
        reason = "自动抓取失败：正文太短，可能是需要 JS 渲染或被反爬拦截的页面"

    raise ExtractFailed("正文抽取失败", reason)


if __name__ == "__main__":
    target = "https://blog.csdn.net/qq_44866828/article/details/171668533"
    print("Jina 可用:", jina_available())
    try:
        content, backend = extract_article(target)
        print(f"成功，后端={backend}，长度={len(content)}")
        print(content[:200])
    except ExtractFailed as exc:
        print("失败:", exc.reason)
