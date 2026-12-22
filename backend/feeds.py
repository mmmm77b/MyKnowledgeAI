"""零依赖抓取工具：HTTP 请求、RSS/Atom 解析、HTML 正文抽取。

刻意不依赖 feedparser / trafilatura，只用标准库 + requests：
- 少两个重依赖（lxml 在 Windows 上还要编译）
- 行为可控，出错容易定位
"""

import re
import ipaddress
import socket
import ssl
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter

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


_session = None


def get_session():
    """全局复用一个 Session，避免每次请求都重建连接池。"""
    global _session
    if _session is None:
        _session = requests.Session()
        adapter = _SystemTrustAdapter()
        _session.mount("https://", adapter)
        _session.mount("http://", HTTPAdapter())
    return _session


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


def http_get(url, timeout=10, ua=DEFAULT_UA, referer=None):
    """GET 一个地址，返回 requests.Response（已 raise_for_status）。

    referer：有些站点的 WAF 要求带来源页（CSDN 不带会返回 521）。
    重定向逐跳校验：每跳之前先 validate_url，防止 302 到内网/云元数据地址绕过初始校验。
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
        resp.raise_for_status()
        return resp
    raise requests.exceptions.TooManyRedirects("重定向次数过多")


# ---------------------------------------------------------------- HTML 抽正文

class _TextExtractor(HTMLParser):
    """把 HTML 变成纯文本：跳过脚本/导航，块级元素补换行。"""

    SKIP = {"script", "style", "noscript", "nav", "aside", "form", "svg", "iframe"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip_depth:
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
