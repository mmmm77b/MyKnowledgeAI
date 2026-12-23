"""RSS / Atom 解析与 HTML 抽正文。

这块是采集链路最容易悄悄坏掉的地方（源站一改格式，解析就空转），
所以用固定样本把行为钉死，不依赖网络。
"""

from datetime import timezone

from backend import feeds

RSS_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>示例源</title>
    <item>
      <title>RSS 标题</title>
      <link>https://example.com/rss-1</link>
      <guid>guid-1</guid>
      <pubDate>Wed, 02 Dec 2026 10:00:00 GMT</pubDate>
      <description>&lt;p&gt;RSS &lt;b&gt;描述&lt;/b&gt;&lt;/p&gt;</description>
    </item>
    <item>
      <title>没有 guid 的条目</title>
      <link>https://example.com/rss-2</link>
    </item>
  </channel>
</rss>
"""

ATOM_SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>原子源</title>
  <entry>
    <title>Atom 标题</title>
    <link rel="alternate" href="https://example.com/atom-1"/>
    <id>urn:uuid:1234</id>
    <updated>2026-12-02T08:30:00Z</updated>
    <summary>原子摘要</summary>
  </entry>
</feed>
"""


def test_parse_rss_items():
    items = feeds.parse_feed(RSS_SAMPLE.encode("utf-8"))

    assert len(items) == 2
    first = items[0]
    assert first["title"] == "RSS 标题"
    assert first["url"] == "https://example.com/rss-1"
    assert first["external_id"] == "guid-1"
    assert first["published_at"].tzinfo is not None
    assert first["published_at"].astimezone(timezone.utc).hour == 10
    # description 里的 HTML 标签要被剥掉
    assert first["summary"] == "RSS 描述"


def test_parse_rss_falls_back_to_link_as_external_id():
    items = feeds.parse_feed(RSS_SAMPLE.encode("utf-8"))

    assert items[1]["external_id"] == "https://example.com/rss-2"
    assert items[1]["published_at"] is None


def test_parse_atom_uses_href_and_published():
    items = feeds.parse_feed(ATOM_SAMPLE.encode("utf-8"))

    assert len(items) == 1
    entry = items[0]
    assert entry["title"] == "Atom 标题"
    assert entry["url"] == "https://example.com/atom-1"
    assert entry["external_id"] == "urn:uuid:1234"
    assert entry["published_at"].astimezone(timezone.utc).hour == 8
    assert entry["summary"] == "原子摘要"


def test_parse_invalid_xml_returns_empty_list():
    assert feeds.parse_feed(b"not xml at all") == []


def test_html_to_text_drops_script_and_style():
    text = feeds.html_to_text(
        "<style>.a{color:red}</style><p>第一段</p><script>evil()</script><p>第二段</p>"
    )

    assert "第一段" in text
    assert "第二段" in text
    assert "evil" not in text
    assert "color:red" not in text


NOISY_ARTICLE_SAMPLE = """<!DOCTYPE html>
<html><head><title>RAG 实战指南</title>
<style>.site-header{color:red}</style>
<script>window.analytics = "noise-script";</script></head>
<body>
<header class="site-header"><div class="logo">站点首页</div>
  <nav><a href="/">首页</a><a href="/hot">热门推荐</a></nav>
</header>
<div class="layout">
  <main>
    <article class="post-content">
      <h1>RAG 实战指南</h1>
      <p>检索增强生成（RAG）把检索与生成组合起来，帮助模型基于资料回答并减少编造。</p>
      <p>第一步是文档切片与向量化，第二步是混合检索与重排，第三步是带引用来源的生成。</p>
      <p>工程落地还要处理重复内容、上下文预算、失败回退与检索结果的可追溯性。</p>
    </article>
  </main>
  <aside class="sidebar">
    <h3>相关推荐</h3>
    <ul><li><a href="/r1">推荐阅读一：另一篇文章</a></li>
    <li><a href="/r2">推荐阅读二：广告位</a></li></ul>
  </aside>
</div>
<div class="comments"><p>评论区：这篇写得不错，欢迎讨论！</p></div>
<footer class="site-footer">Copyright 2026 示例站点 联系方式 关于我们</footer>
</body></html>"""


def test_html_to_main_text_keeps_article_and_drops_page_chrome():
    text = feeds.html_to_main_text(NOISY_ARTICLE_SAMPLE)
    assert "RAG 实战指南" in text
    assert "检索增强生成" in text and "带引用来源的生成" in text
    assert "工程落地还要处理重复内容" in text
    for noise in ("站点首页", "热门推荐", "相关推荐", "推荐阅读二",
                  "评论区", "Copyright 2026", "noise-script", "color:red"):
        assert noise not in text


def test_html_to_main_text_returns_empty_for_short_or_link_only_pages():
    assert feeds.html_to_main_text("") == ""
    assert feeds.html_to_main_text("<p>太短</p>") == ""
    links = "".join(
        f'<li><a href="/{i}">这是一条导航链接标题 {i}</a></li>' for i in range(1, 12)
    )
    assert feeds.html_to_main_text(f"<div><ul>{links}</ul></div>") == ""


def test_parse_date_handles_rfc822_and_iso():
    rfc = feeds.parse_date("Wed, 02 Dec 2026 10:00:00 GMT")
    iso = feeds.parse_date("2026-12-02T10:00:00Z")

    assert rfc == iso
    assert rfc.tzinfo is not None


def test_parse_date_returns_none_for_garbage():
    assert feeds.parse_date("") is None
    assert feeds.parse_date("昨天") is None
