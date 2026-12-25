"""可选 Apprise 通知通道：设了 MKAI_APPRISE_URLS 才启用，失败静默不影响站内通知。

Apprise 支持 100+ 通知服务（Telegram、飞书、钉钉、Discord、Webhook 等）；
配置示例：MKAI_APPRISE_URLS=tgram://bot_token/chat_id,json://...
"""

import os
import threading


def configured_urls():
    raw = (os.environ.get("MKAI_APPRISE_URLS") or "").strip()
    if not raw:
        return []
    return [u.strip() for u in raw.split(",") if u.strip()]


def _apprise_cls():
    from apprise import Apprise
    return Apprise


def notify(text, title="MyKnowledgeAI"):
    urls = configured_urls()
    if not urls:
        return False
    try:
        apprise = _apprise_cls()()
        for url in urls:
            apprise.add(url)
        return bool(apprise.notify(title=title, body=text))
    except Exception:
        return False


def notify_async(text, title="MyKnowledgeAI"):
    """后台线程发 Apprise 通知（不阻塞通知落库/接口返回）。"""
    if not configured_urls():
        return
    threading.Thread(target=notify, args=(text, title), daemon=True).start()
