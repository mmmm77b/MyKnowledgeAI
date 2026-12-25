"""联网搜索（可选）：优先用成熟库 ddgs（MIT，多搜索后端），不需要 API key。

- ddgs 9.16.1 `DDGS().text()`：结构化返回 title/href/body；
- 没装 ddgs 或 ddgs 抛错 → 回退原 DuckDuckGo HTML 端点正则解析；
- 网络不通 / 解析失败 → 返回 []（调用方自己兜）
- 给 agent 的 web_search 工具、GET /web/search 接口用
"""

import html as html_mod
import os
import re
from urllib.parse import parse_qs, unquote, urlparse

import requests

try:
    from ddgs import DDGS
except Exception:
    DDGS = None

DDG_HTML = "https://html.duckduckgo.com/html/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
DEFAULT_DDGS_BACKEND = "duckduckgo,brave,startpage,mojeek,yahoo"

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


def _ddgs_search(query, top_k=5, timeout=15):
    """ddgs 文本搜索 → [{title, url, snippet}]；DDGS 不可用/异常返回 None 让上层回退。"""
    if DDGS is None:
        return None
    backend = (os.environ.get("MKAI_WEB_SEARCH_BACKEND") or "").strip() or DEFAULT_DDGS_BACKEND
    proxy = (os.environ.get("MKAI_WEB_SEARCH_PROXY") or "").strip() or None
    if proxy:
        os.environ.setdefault("DDGS_PROXY", proxy)   # ddgs 9.16.1 的 proxy= 参数不可靠，走它原生 env
    try:
        with DDGS(timeout=timeout) as engine:
            rows = engine.text(query, max_results=top_k, backend=backend)
    except Exception:
        return None
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            title = row.get("title") or ""
            url = row.get("href") or row.get("url") or ""
            snippet = row.get("body") or row.get("snippet") or ""
        else:
            title = getattr(row, "title", "") or ""
            url = getattr(row, "href", "") or getattr(row, "url", "") or ""
            snippet = getattr(row, "body", "") or getattr(row, "snippet", "") or ""
        if not url:
            continue
        out.append({"title": title, "url": url, "snippet": snippet})
        if len(out) >= top_k:
            break
    return out


def _search_duckduckgo_html(query, top_k=5, timeout=15):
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


def search(query, top_k=5, timeout=15):
    """优先 ddgs（成熟库），失败回退旧 DuckDuckGo HTML 解析。失败 → []。"""
    q = (query or "").strip()
    if not q:
        return []
    out = _ddgs_search(q, top_k=top_k, timeout=timeout)
    if out is not None:
        return out
    return _search_duckduckgo_html(q, top_k=top_k, timeout=timeout)
