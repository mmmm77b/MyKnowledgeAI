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


def test_parse_date_handles_rfc822_and_iso():
    rfc = feeds.parse_date("Wed, 02 Dec 2026 10:00:00 GMT")
    iso = feeds.parse_date("2026-12-02T10:00:00Z")

    assert rfc == iso
    assert rfc.tzinfo is not None


def test_parse_date_returns_none_for_garbage():
    assert feeds.parse_date("") is None
    assert feeds.parse_date("昨天") is None
