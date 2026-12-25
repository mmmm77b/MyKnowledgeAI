"""零依赖抓取工具：HTTP 请求、RSS/Atom 解析、HTML 正文抽取。

刻意不依赖 feedparser / trafilatura，只用标准库 + requests：
- 少两个重依赖（lxml 在 Windows 上还要编译）
- 行为可控，出错容易定位
"""

import re
import ipaddress
import os
import socket
import ssl
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter

try:
    from curl_cffi import requests as cffi_requests
except Exception:  # 未安装时退回 requests，保持旧环境可运行
    cffi_requests = None

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


class _SystemTrustAdapter(HTTPAdapter):
    """用 Windows 系统证书库做 TLS 校验。

    这台机器上装了 HTTPS 解密代理，根证书只进了 Windows 证书库，
    requests 默认的 certifi 包认不出来，会报 self-signed certificate。
    ssl.create_default_context() 在 Windows 上会读系统库，于是就能通。
    """

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = ssl.create_default_context()
        return super().init_poolmanager(*args, **kwargs)


_session_local = threading.local()


def get_session():
    """每个线程复用一个 Session，避免每次请求都重建连接池。

    抓取现在是有限并发（多线程），requests.Session 不保证线程安全，
    按线程隔离后各线程有自己的连接池/Cookie 状态，互不串扰。
    优先用 curl_cffi 模拟浏览器 TLS/JA3/HTTP2 指纹（免费开源反爬能力）；
    未安装 curl_cffi 时退回 requests。
    """
    session = getattr(_session_local, "session", None)
    if session is None:
        if cffi_requests is not None:
            session = cffi_requests.Session(impersonate="chrome")
        else:
            session = requests.Session()
            adapter = _SystemTrustAdapter()
            session.mount("https://", adapter)
            session.mount("http://", HTTPAdapter())
        _session_local.session = session
    return session


def _is_private_ip(ip):
    """SSRF 防护：内网/环回/链路本地/保留/多播/未指定 都算「不该抓的地址」。"""
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def validate_url(url):
    """SSRF 防护：只允许 http/https，并拒绝内网地址。

    返回 (ok, reason)。域名会先 DNS 解析，解析出的任一 IP 是内网就拒绝。
    （大白话：防「让服务去抓自己电脑内部地址」的漏洞。）
    """
    try:
        parsed = urlparse(url or "")
    except Exception:
        return False, "URL 无法解析"
    if parsed.scheme.lower() not in ("http", "https"):
        return False, "只允许 http / https 链接"
    host = (parsed.hostname or "").strip()
    if not host:
        return False, "URL 缺少主机名"

    # 主机名本身是 IP
    try:
        if _is_private_ip(ipaddress.ip_address(host)):
            return False, "不允许访问内网地址"
        return True, ""
    except ValueError:
        pass  # 不是 IP，是域名 → 走 DNS 解析

    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return False, "域名无法解析"
    for info in infos:
        addr = info[4][0]
        try:
            if _is_private_ip(ipaddress.ip_address(addr)):
                return False, "不允许访问内网地址"
        except ValueError:
            continue
    return True, ""


def _flare_solverr_url():
    return (os.environ.get("MKAI_FLARESOLVERR_URL") or "").strip().rstrip("/")


def _looks_blocked(resp):
    if resp.status_code in (403, 429, 503):
        return True
    if resp.status_code == 200:
        text = (getattr(resp, "text", "") or "")[:2000].lower()
        return "just a moment" in text or "cf-chl" in text
    return False


def _flare_solverr_get(url, timeout):
    """调用自托管 FlareSolverr 解 Cloudflare/DDoS-GUARD 挑战，返回 Response 兼容对象。"""
    base = _flare_solverr_url()
    if not base:
        return None
    payload = {
        "cmd": "request.get",
        "url": url,
        "maxTimeout": int(max(1, timeout) * 1000),
    }
    try:
        result = requests.post(base + "/v1", json=payload, timeout=timeout + 15)
        data = result.json()
    except Exception:
        return None
    if data.get("status") != "ok" or not isinstance(data.get("solution"), dict):
        return None
    solution = data["solution"]
    final_url = solution.get("url") or url
    ok, _ = validate_url(final_url)
    if not ok:
        return None
    resp = requests.Response()
    resp.status_code = int(solution.get("status") or 200)
    resp._content = (solution.get("response") or "").encode("utf-8", "replace")
    resp.headers = requests.structures.CaseInsensitiveDict(
        solution.get("headers") or {}
    )
    resp.url = final_url
    resp.encoding = "utf-8"
    return resp


def http_get(url, timeout=10, ua=DEFAULT_UA, referer=None):
    """GET 一个地址，返回 requests.Response（已 raise_for_status）。

    referer：有些站点的 WAF 要求带来源页（CSDN 不带会返回 521）。
    重定向逐跳校验：每跳之前先 validate_url，防止 302 到内网/云元数据地址绕过初始校验。
    被 403/429/503 或 Cloudflare 挑战拦截且配置了 MKAI_FLARESOLVERR_URL 时，
    自动走自托管 FlareSolverr 兜底一次。
    """
    headers = {"User-Agent": ua, "Accept": "*/*"}
    if referer:
        headers["Referer"] = referer
    session = get_session()
    current = url
    for _ in range(5 + 1):
        ok, reason = validate_url(current)
        if not ok:
            raise requests.exceptions.InvalidURL(f"拒绝访问：{reason}")
        resp = session.get(current, timeout=timeout, headers=headers,
                           allow_redirects=False)
        if resp.is_redirect:
            location = resp.headers.get("location")
            if not location:
                resp.raise_for_status()
                return resp
            current = urljoin(current, location)
            continue
        if _looks_blocked(resp):
            solved = _flare_solverr_get(current, timeout)
            if solved is not None:
                solved.raise_for_status()
                return solved
        resp.raise_for_status()
        return resp
    raise requests.exceptions.TooManyRedirects("重定向次数过多")


# ---------------------------------------------------------------- HTML 抽正文

class _TextExtractor(HTMLParser):
    """统一 HTML 文本抽取器（feeds 与 doc_parse 共用）。

    - 跳过脚本/样式/模板/svg/iframe 与导航/侧栏/表单等页面噪音
    - 块级元素前后补换行，尽量保留段落/标题/列表/表格结构
    - capture_title=True 时把 <title> 单独收集到 title_parts（不计入正文）
    """

    SKIP = {
        "script", "style", "noscript", "template", "svg", "iframe",
        "nav", "aside", "form",
    }
    BLOCK = {
        "p", "div", "br", "hr", "li", "ul", "ol", "tr", "td", "th", "table",
        "h1", "h2", "h3", "h4", "h5", "h6", "article", "section",
        "header", "footer", "main", "aside", "nav", "blockquote", "pre",
        "title", "dt", "dd", "figure", "figcaption",
    }

    def __init__(self, capture_title=False):
        super().__init__(convert_charrefs=True)
        self.capture_title = capture_title
        self._skip_depth = 0
        self._in_title = False
        self.title_parts = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        if tag in self.SKIP:
            self._skip_depth += 1
            return
        if self.capture_title and tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if (tag or "").lower() in ("br", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag in self.SKIP:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self.capture_title and tag == "title":
            self._in_title = False
            self.parts.append("\n")
            return
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        self.parts.append(data)


def html_to_text(html):
    """HTML -> 纯文本，压掉多余空白。"""
    if not html:
        return ""
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        return ""
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_document_text(html):
    """本地 HTML 文档 -> 纯文本：优先 <title> 作首行，正文按块分行并压缩空白。"""
    if not html:
        return ""
    parser = _TextExtractor(capture_title=True)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return ""
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    body_lines = []
    for line in "".join(parser.parts).splitlines():
        cleaned = re.sub(r"[^\S\n]+", " ", line).strip()
        if cleaned:
            body_lines.append(cleaned)
    out = []
    if title:
        out.append(title)
    if body_lines:
        if out:
            out.append("")
        out.extend(body_lines)
    return "\n".join(out).strip()


# ---------------------------------------------------------------- 轻量正文提取
# 纯标准库 readability-lite：建轻量 DOM → 跳过导航/页脚/广告/评论 → 按文本长度、
# 段落数与链接密度给容器打分 → 选最像正文的节点。失败或太短时调用方回退
# html_to_text，不引入 lxml / readability-lxml 等依赖。

_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
_MAIN_SKIP_TAGS = {
    "script", "style", "noscript", "template", "svg", "iframe", "canvas",
    "nav", "aside", "footer", "header", "form", "button", "select",
    "input", "textarea", "dialog", "menu",
}
_MAIN_BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "li", "tr", "h1", "h2", "h3",
    "h4", "h5", "h6", "blockquote", "pre", "br", "hr", "table", "ul", "ol",
    "figure", "figcaption", "dd", "dt",
}
_MAIN_CANDIDATE_TAGS = {"article", "main", "div", "section", "td", "body"}
_NOISE_ID_RE = re.compile(
    r"(?:^|[-_\s])(comment|comments|sidebar|footer|header|nav|menu|ad|ads|"
    r"advert|banner|promo|related|recommend|share|social|toolbar|breadcrumb|"
    r"popup|modal|cookie|subscribe|login|copyright|disclaimer|newsletter|tags)"
    r"(?:$|[-_\s\d])",
    re.I,
)
_AUTO_CLOSE = {
    "p": {"p"},
    "li": {"li"},
    "tr": {"tr"},
    "td": {"td", "th"},
    "th": {"td", "th"},
}


class _Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.parent = parent


class _DOMBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("document")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        if not tag:
            return
        closes = _AUTO_CLOSE.get(tag)
        if closes:
            while len(self.stack) > 1 and self.stack[-1].tag in closes:
                self.stack.pop()
        node = _Node(tag, dict(attrs or []), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        tag = (tag or "").lower()
        if tag:
            node = _Node(tag, dict(attrs or []), self.stack[-1])
            self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if data:
            self.stack[-1].children.append(data)


def _node_hidden(node):
    if node.tag in _MAIN_SKIP_TAGS:
        return True
    attrs = node.attrs or {}
    if "hidden" in attrs or str(attrs.get("aria-hidden", "")).lower() == "true":
        return True
    style = str(attrs.get("style") or "").lower().replace(" ", "")
    if "display:none" in style or "visibility:hidden" in style:
        return True
    ident = ((attrs.get("id") or "") + " " + (attrs.get("class") or "")).strip()
    if ident and node.tag not in ("article", "main", "body", "p"):
        if _NOISE_ID_RE.search(ident):
            return True
    return False


def _collect_text(node, in_link=False):
    if isinstance(node, str):
        return node
    if node.tag == "document":
        return "".join(_collect_text(c, in_link) for c in node.children)
    if _node_hidden(node):
        return ""
    parts = []
    if node.tag in _MAIN_BLOCK_TAGS:
        parts.append("\n")
    for child in node.children:
        parts.append(_collect_text(child, in_link or node.tag == "a"))
    if node.tag in _MAIN_BLOCK_TAGS:
        parts.append("\n")
    return "".join(parts)


def _collect_link_text(node, in_link=False):
    if isinstance(node, str):
        return node if in_link else ""
    if node.tag == "document":
        return "".join(_collect_link_text(c, in_link) for c in node.children)
    if _node_hidden(node):
        return ""
    inside = in_link or node.tag == "a"
    return "".join(_collect_link_text(c, inside) for c in node.children)


def _count_paragraphs(node):
    if isinstance(node, str):
        return 0
    if node.tag != "document" and _node_hidden(node):
        return 0
    total = 1 if node.tag in ("p", "li", "h2", "h3", "h4", "blockquote") else 0
    return total + sum(_count_paragraphs(c) for c in node.children)


def _clean_main_text(text):
    lines = []
    for line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cleaned = re.sub(r"[^\S\n]+", " ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines).strip()


def _find_title(root):
    title_parts = []
    h1_parts = []

    def walk(node):
        if isinstance(node, str):
            return
        if node.tag == "title":
            title_parts.append("".join(_collect_text(c) for c in node.children if isinstance(c, str)))
            return
        if node.tag == "h1" and not h1_parts:
            h1_parts.append(_collect_text(node))
        for child in node.children:
            walk(child)

    walk(root)
    raw = "".join(title_parts).strip() or "".join(h1_parts).strip()
    return re.sub(r"\s+", " ", raw).strip()


def html_to_main_text(html):
    """轻量正文提取：返回最像文章正文的纯文本；失败/太短返回 ""（调用方回退 html_to_text）。"""
    if not html or len(html) < 50:
        return ""
    builder = _DOMBuilder()
    try:
        builder.feed(html)
        builder.close()
    except Exception:
        return ""
    root = builder.root
    best = None
    best_score = 0.0

    def walk(node):
        nonlocal best, best_score
        if isinstance(node, str):
            return
        if node.tag != "document" and _node_hidden(node):
            return
        if node.tag in _MAIN_CANDIDATE_TAGS:
            text = _clean_main_text(_collect_text(node))
            if len(text) >= 80:
                link_len = len(_clean_main_text(_collect_link_text(node)))
                density = link_len / max(1, len(text))
                if density <= 0.55:
                    para = _count_paragraphs(node)
                    score = len(text) * (1.0 - min(0.8, density)) + 30 * min(para, 20)
                    if node.tag in ("article", "main"):
                        score *= 1.15
                    elif node.tag == "body":
                        score *= 0.8
                    if score > best_score:
                        best_score = score
                        best = node
        for child in node.children:
            walk(child)

    walk(root)
    if best is None:
        return ""
    body = _clean_main_text(_collect_text(best))
    if len(body) < 80:
        return ""
    title = _find_title(root)
    if title and title.casefold() not in body.casefold()[:1000]:
        body = title + "\n\n" + body
    return body


# ---------------------------------------------------------------- RSS / Atom

def _local(tag):
    """去掉命名空间，只留标签本地名。"""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _child(node, name):
    for child in node:
        if _local(child.tag) == name:
            return child
    return None


def _text(node, *names):
    for name in names:
        child = _child(node, name)
        if child is not None:
            value = "".join(child.itertext()).strip()
            if value:
                return value
    return ""


def _link_of(node):
    """取条目链接：RSS 是 <link>文本</link>，Atom 是 <link href="..."/>。"""
    child = _child(node, "link")
    if child is None:
        return ""
    href = (child.get("href") or "").strip()
    if href:
        return href
    return "".join(child.itertext()).strip()


def parse_date(raw):
    """解析 RFC822 或 ISO8601 时间，统一成 UTC aware datetime。"""
    if not raw:
        return None
    raw = raw.strip()
    parsed = None
    try:
        parsed = parsedate_to_datetime(raw)
    except Exception:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_feed(content):
    """解析 RSS 2.0 / RSS 1.0(RDF) / Atom，返回统一结构的列表。

    content 传 bytes，让 ElementTree 按 XML 声明自己决定编码，
    避免中文站点（gb2312/gbk）被 requests 猜错解码。
    """
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return []

    kind = _local(root.tag)
    if kind == "rss":
        channel = next((c for c in root if _local(c.tag) == "channel"), None)
        if channel is None:
            return []
        nodes = [c for c in channel if _local(c.tag) == "item"]
    elif kind == "feed":
        nodes = [c for c in root if _local(c.tag) == "entry"]
    else:
        nodes = [c for c in root if _local(c.tag) == "item"]

    items = []
    for node in nodes:
        title = _text(node, "title")
        url = _link_of(node)
        if not title or not url:
            continue
        guid = _text(node, "guid", "id") or url
        published = parse_date(_text(node, "pubDate", "published", "updated", "date"))
        summary = html_to_text(
            _text(node, "description", "summary", "encoded", "content")
        )
        items.append(
            {
                "external_id": guid,
                "title": html_to_text(title) or title,
                "url": url,
                "published_at": published,
                "summary": summary,
            }
        )
    return items


# ---------------------------------------------------------------- 列表页抽链接

class _LinkCollector(HTMLParser):
    """从列表页里收集 <a href="...">文字</a>。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._href = None
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href") or ""
            self._buf = []

    def handle_data(self, data):
        if self._href is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            text = " ".join("".join(self._buf).split())
            if text:
                self.links.append((self._href, text))
            self._href = None
            self._buf = []


def extract_links(html):
    """返回 [(href, text), ...]。"""
    collector = _LinkCollector()
    try:
        collector.feed(html or "")
    except Exception:
        return []
    return collector.links
