"""联网搜索（可选）：DuckDuckGo HTML 端点，不需要 API key。

- 网络不通 / 解析失败 → 返回 []（调用方自己兜）
- 给 agent 的 web_search 工具、GET /web/search 接口用
"""

import html as html_mod
import re
from urllib.parse import parse_qs, unquote, urlparse

import requests

DDG_HTML = "https://html.duckduckgo.com/html/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

_RESULT_RE = re.compile(
    r'<a[^>]*class="result__a"[^>]*href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.S,
)
_SNIPPET_RE = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)


def _clean(text):
    return html_mod.unescape(re.sub(r"<.*?>", "", text or "")).strip()


def _real_url(url):
    """DDG 的链接有时是 //duckduckgo.com/l/?uddg=... 包一层 → 取里面真 url。"""
    if "uddg=" in url:
        q = parse_qs(urlparse(url if url.startswith("http") else "https:" + url).query)
        if q.get("uddg"):
            return unquote(q["uddg"][0])
    return url


def search(query, top_k=5, timeout=15):
    """DuckDuckGo HTML 搜索 → [{title, url, snippet}]。失败 → []。"""
    if not (query or "").strip():
        return []
    try:
        resp = requests.post(
            DDG_HTML,
            data={"q": query},
            headers={"User-Agent": UA},
            timeout=timeout,
        )
        resp.raise_for_status()
        body = resp.text
    except Exception:
        return []

    snippets = [_clean(s) for s in _SNIPPET_RE.findall(body)]
    out = []
    for i, m in enumerate(_RESULT_RE.finditer(body)):
        out.append({
            "title": _clean(m.group("title")),
            "url": _real_url(html_mod.unescape(m.group("url"))),
            "snippet": snippets[i] if i < len(snippets) else "",
        })
        if len(out) >= top_k:
            break
    return out
