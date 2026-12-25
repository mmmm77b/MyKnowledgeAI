"""采集适配器：把不同平台统一成 RawItem。

一种逻辑源可以挂多个后端（见 data/sources.json），按 priority 依次尝试，
前一个抛异常就自动换下一个 —— 这就是"备选后端自动切换"。
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urljoin

import re
import time

from backend.feeds import (
    DEFAULT_UA,
    extract_links,
    html_to_text,
    http_get,
    parse_feed,
)


@dataclass
class RawItem:
    """所有后端统一输出这个结构。"""

    external_id: str
    title: str
    url: str
    published_at: datetime | None = None
    engagement: float = 0.0
    summary: str = ""


# ---------------------------------------------------------------- 关键词过滤

def keyword_match(text, keywords):
    """标题/摘要里是否出现关键词。

    空关键词 = 不做过滤 = 全部命中（调用方就不用再自己判断一次）。

    短英文词（AI/LLM/GPT）必须不挨着别的英文字母，否则 "said" 里也含 "ai"。
    注意不能用 \\b：Python 把中文也算 \\w，导致 "AI技术" 里 AI 后面没有词边界，
    会被误判成不匹配。所以这里只禁止紧挨着 [A-Za-z0-9]。
    """
    if not keywords:
        return True

    blob = (text or "").lower()
    for word in keywords:
        word = word.lower()
        if word.isascii() and len(word) <= 4:
            pattern = rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])"
            if re.search(pattern, blob):
                return True
        elif word in blob:
            return True
    return False


def _timeout(options, settings, default=10):
    """单源可覆盖全局超时：backend.timeout_seconds > settings.timeout_seconds > default。"""
    for value in (options.get("timeout_seconds"), settings.get("timeout_seconds"), default):
        try:
            return max(1.0, float(value))
        except (TypeError, ValueError):
            continue
    return float(default)


# ---------------------------------------------------------------- RSS

def backend_rss(options, settings):
    """任何 RSS/Atom 源都能用，只要给一个 url。

    可选 keywords：只在标题/摘要里出现这些词时才保留。
    综合科技站必须配这个，否则会把娱乐体育新闻一起抓进来。
    可选 limit：只保留前 N 条（防止超大历史 RSS 一次灌入）。
    可选 max_age_days：只保留最近 N 天发布的条目（无发布时间的保留）。
    """
    resp = http_get(
        options["url"],
        timeout=_timeout(options, settings),
        ua=settings.get("user_agent", DEFAULT_UA),
    )
    entries = parse_feed(resp.content)
    if not entries:
        raise ValueError("解析出 0 条，可能返回的不是 RSS（常见于被换成 HTML 页）")

    keywords = options.get("keywords", [])
    if keywords:
        entries = [
            entry
            for entry in entries
            if keyword_match(entry["title"] + " " + entry.get("summary", ""), keywords)
        ]

    max_age_days = options.get("max_age_days")
    if max_age_days is not None:
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=float(max_age_days))
            entries = [
                e for e in entries
                if not e.get("published_at") or e["published_at"] >= cutoff
            ]
        except (TypeError, ValueError):
            pass

    limit = options.get("limit")
    if limit is not None:
        try:
            entries = entries[:max(0, int(limit))]
        except (TypeError, ValueError):
            pass

    return [
        RawItem(
            external_id=e["external_id"],
            title=e["title"],
            url=e["url"],
            published_at=e["published_at"],
            engagement=0.0,
            summary=e["summary"],
        )
        for e in entries
    ]


# ---------------------------------------------------------------- Hacker News

def backend_hn_algolia(options, settings):
    """Hacker News 官方 Algolia 搜索 API，自带 points / comments 热度信号。"""
    days = options.get("days", 3)
    hits = options.get("hits", 50)
    since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    url = (
        "https://hn.algolia.com/api/v1/search"
        f"?tags=story&query={quote(options.get('query', 'AI'))}"
        f"&hitsPerPage={hits}&numericFilters=created_at_i>{since}"
    )
    data = http_get(url, timeout=settings.get("timeout_seconds", 10)).json()

    keywords = options.get("keywords", [])
    items = []
    for hit in data.get("hits", []):
        title = (hit.get("title") or "").strip()
        object_id = str(hit.get("objectID") or "")
        if not title or not object_id:
            continue
        # Algolia 是按全文相关度搜的，标题里没有 AI 词的直接丢掉
        if keywords and not keyword_match(title, keywords):
            continue
        link = hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}"
        created = hit.get("created_at_i")
        published = (
            datetime.fromtimestamp(created, tz=timezone.utc) if created else None
        )
        points = hit.get("points") or 0
        comments = hit.get("num_comments") or 0
        items.append(
            RawItem(
                external_id=f"hn:{object_id}",
                title=title,
                url=link,
                published_at=published,
                engagement=float(points) + 0.5 * float(comments),
                summary="",
            )
        )
    return items


# ---------------------------------------------------------------- CSDN

def _to_number(value):
    """把 "3.1w" / "1,245" / 125 这类值统一成 float。"""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(",", "")
    if not text:
        return 0.0
    multiplier = 1.0
    if text.endswith("w"):
        multiplier, text = 10000.0, text[:-1]
    elif text.endswith("k"):
        multiplier, text = 1000.0, text[:-1]
    try:
        return float(text) * multiplier
    except ValueError:
        return 0.0


def _csdn_fetch(page, page_size, timeout, ua):
    """取 CSDN 热榜一页 JSON。

    CSDN 的 WAF 不带 Referer 会返回 521，而且要限速：
    失败退避 1.5 秒重试一次，再不行才抛给上层（上层的适配器链会继续降级）。
    """
    url = (
        "https://blog.csdn.net/phoenix/web/blog/hot-rank"
        f"?page={page}&pageSize={page_size}"
    )
    last_error = None
    for attempt in range(2):
        try:
            response = http_get(
                url,
                timeout=timeout,
                ua=ua,
                referer="https://blog.csdn.net/rank/list",
            )
            return response.json()
        except Exception as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1.5)
    raise last_error


def backend_csdn_hot(options, settings):
    """CSDN 全站热榜（官方 JSON 接口，无需登录）。

    接口返回的是"当前小时的热榜"，字段里没有发布时间，
    但有个 period（形如 2026-12-01-23，北京时间），拿它当时间用。
    """
    page_size = options.get("page_size", 25)
    pages = options.get("pages", 1)
    keywords = options.get("keywords", [])
    timeout = settings.get("timeout_seconds", 10)
    ua = settings.get("user_agent", DEFAULT_UA)

    items = []
    for page in range(max(1, pages)):
        data = _csdn_fetch(page, page_size, timeout, ua)
        rows = data.get("data") or []
        if not rows:
            if page == 0:
                raise ValueError("CSDN 热榜返回 0 条，接口可能改了")
            break

        for row in rows:
            title = (row.get("articleTitle") or "").strip()
            link = (row.get("articleDetailUrl") or "").strip()
            if not title or not link:
                continue
            if keywords and not keyword_match(title, keywords):
                continue

            views = _to_number(row.get("viewCount"))
            favors = _to_number(row.get("favorCount"))
            comments = _to_number(row.get("commentCount"))

            items.append(
                RawItem(
                    external_id=str(row.get("productId") or link),
                    title=title,
                    url=link,
                    published_at=_csdn_period(row.get("period")),
                    # 阅读 1 分、点赞 5 分、评论 10 分
                    engagement=views + 5 * favors + 10 * comments,
                    summary="",
                )
            )
    return items


def _csdn_period(period):
    """把 "2026-12-01-23"（北京时间）转成 UTC datetime。"""
    if not period:
        return None
    try:
        local = datetime.strptime(str(period), "%Y-%m-%d-%H")
    except ValueError:
        return None
    return local.replace(tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)


# ---------------------------------------------------------------- arXiv

def backend_arxiv_api(options, settings):
    """arXiv 官方 API，按提交时间倒序。"""
    categories = options.get("categories") or ["cs.AI"]
    max_results = options.get("max_results", 30)
    query = " OR ".join(f"cat:{c}" for c in categories)
    url = (
        "http://export.arxiv.org/api/query"
        f"?search_query={quote(query)}"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={max_results}"
    )
    resp = http_get(url, timeout=_timeout(options, settings))
    entries = parse_feed(resp.content)

    items = []
    for e in entries:
        items.append(
            RawItem(
                external_id=e["external_id"],
                title=e["title"],
                url=e["url"],
                published_at=e["published_at"],
                # arXiv 没有互动量，用 0 表示"纯新"，靠多源佐证补
                engagement=0.0,
                summary=e["summary"],
            )
        )
    return items


# ---------------------------------------------------------------- 列表页

def backend_html_list(options, settings):
    """没有 API 也没有 RSS 的站点：抓列表页里的链接。

    options:
      url            列表页地址
      link_contains  只保留包含这个子串的链接（过滤导航）
      title_contains 只保留标题包含这个子串的链接（更精确的过滤，如 GitHub trending 的 " / "）
      min_title_len  标题最少字数
    """
    resp = http_get(
        options["url"],
        timeout=settings.get("timeout_seconds", 10),
        ua=settings.get("user_agent", DEFAULT_UA),
    )
    contains = options.get("link_contains", "")
    title_contains = options.get("title_contains", "")
    min_len = options.get("min_title_len", 8)
    limit = options.get("limit", 30)

    items = []
    seen = set()
    for href, text in extract_links(resp.text):
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        full = urljoin(options["url"], href)
        if contains and contains not in full:
            continue
        if title_contains and title_contains not in text:
            continue
        if len(text) < min_len or len(text) > 120:
            continue
        if full in seen:
            continue
        seen.add(full)
        items.append(
            RawItem(
                external_id=full,
                title=text,
                url=full,
                published_at=None,
                engagement=0.0,
                summary="",
            )
        )
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------- GitHub Trending

# 从 GitHub Trending 页面里切出 article.Box-row 卡片
_TRENDING_CARD_RE = re.compile(
    r'<article[^>]*class="[^"]*Box-row[^"]*"[^>]*>(.*?)</article>',
    re.S,
)
_TRENDING_H2_RE = re.compile(r"<h2[^>]*>(.*?)</h2>", re.S)
_TRENDING_A_RE = re.compile(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_TRENDING_P_RE = re.compile(r"<p(?:\s[^>]*)?>(.*?)</p>", re.S)
_TRENDING_LANG_RE = re.compile(
    r'itemprop="programmingLanguage"[^>]*>(.*?)</span>', re.S
)
_TRENDING_TODAY_RE = re.compile(r"([\d,]+)\s*stars today", re.I)


def _text(raw):
    """把一段 HTML 片段抽成纯文本（去掉标签、压空白）。"""
    return " ".join(html_to_text(raw or "").split())


def backend_github_trending(options, settings):
    """GitHub Trending 专用适配器：精确解析 article.Box-row 卡片的仓库。

    比通用 html_list 强的地方：
    - 直接按卡片结构解析（不靠标题里碰运气的 " / " 过滤）
    - 额外拿到 description 当 summary、stars today 当 engagement
    - 拿 language / stars total 拼进 summary，让笔记更有料

    这是参考 GitHub 上 gh-trending-rss 一类项目的做法：用 article.Box-row
    作为锚点，逐卡片取 h2 链接、描述、语言、star 数。
    """
    url = options.get("url") or "https://github.com/trending"
    resp = http_get(
        url,
        timeout=settings.get("timeout_seconds", 10),
        ua=settings.get("user_agent", DEFAULT_UA),
    )

    items = []
    seen = set()
    for card in _TRENDING_CARD_RE.findall(resp.text):
        h2_match = _TRENDING_H2_RE.search(card)
        if not h2_match:
            continue
        link_match = _TRENDING_A_RE.search(h2_match.group(1))
        if not link_match:
            continue

        href = link_match.group(1).strip()
        if not href.startswith("/"):
            continue
        repo_path = href.strip("/")          # owner/repo
        if "/" not in repo_path:
            continue
        repo_url = urljoin(url, href)
        if repo_url in seen:
            continue
        seen.add(repo_url)

        # 仓库名：h2 里 a 的文本是 "owner / repo"（带空格）
        repo_name = _text(link_match.group(2)).replace(" / ", "/").replace(" ", "")

        desc = ""
        p_match = _TRENDING_P_RE.search(card)
        if p_match:
            desc = _text(p_match.group(1))

        language = ""
        lang_match = _TRENDING_LANG_RE.search(card)
        if lang_match:
            language = _text(lang_match.group(1))

        stars_total = 0
        forks = 0
        for a_href, a_text in _TRENDING_A_RE.findall(card):
            if a_href.endswith("/stargazers"):
                stars_total = _to_number(_text(a_text))
            elif a_href.endswith("/forks"):
                forks = _to_number(_text(a_text))

        stars_today = 0
        today_match = _TRENDING_TODAY_RE.search(card)
        if today_match:
            stars_today = _to_number(today_match.group(1))

        summary_bits = []
        if desc:
            summary_bits.append(desc)
        meta = []
        if language:
            meta.append(language)
        if stars_total:
            meta.append(f"⭐ {int(stars_total)}")
        if stars_today:
            meta.append(f"今日 +{int(stars_today)}")
        if meta:
            summary_bits.append(" · ".join(meta))

        items.append(
            RawItem(
                external_id=repo_url,
                title=repo_name,
                url=repo_url,
                published_at=None,
                engagement=float(stars_today),
                summary="\n".join(summary_bits),
            )
        )
        if len(items) >= options.get("limit", 25):
            break

    return items


# 实现注册表：配置里写 impl 名字就能用
BACKENDS = {
    "rss": backend_rss,
    "hn_algolia": backend_hn_algolia,
    "csdn_hot": backend_csdn_hot,
    "arxiv_api": backend_arxiv_api,
    "html_list": backend_html_list,
    "github_trending": backend_github_trending,
}
