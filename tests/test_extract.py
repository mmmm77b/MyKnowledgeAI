"""正文抽取后端链：local → jina → 抛 ExtractFailed。

用 monkeypatch 模拟各后端，不碰网络。
"""

import pytest

from backend import extract


def test_local_success_short_circuits(monkeypatch):
    monkeypatch.setattr(extract, "extract_local", lambda url, fallback="": ("x" * 200, ""))
    monkeypatch.setattr(extract, "jina_available", lambda: True)

    def should_not_call(url, fallback=""):
        raise AssertionError("本地抓到就不该再走 Jina")

    monkeypatch.setattr(extract, "extract_jina", should_not_call)

    text, backend = extract.extract_article("https://example.com")

    assert backend == "local"
    assert len(text) == 200


def test_falls_back_to_jina_when_local_too_short(monkeypatch):
    monkeypatch.setattr(extract, "extract_local", lambda url, fallback="": ("短", "HTTPError: 521"))
    monkeypatch.setattr(extract, "jina_available", lambda: True)
    monkeypatch.setattr(extract, "extract_jina", lambda url, fallback="": "j" * 200)

    text, backend = extract.extract_article("https://example.com")

    assert backend == "jina"
    assert len(text) == 200


def test_raises_with_reason_when_all_backends_fail(monkeypatch):
    monkeypatch.setattr(extract, "extract_local", lambda url, fallback="": ("", "HTTPError: 521"))
    monkeypatch.setattr(extract, "jina_available", lambda: False)

    with pytest.raises(extract.ExtractFailed) as info:
        extract.extract_article("https://example.com")

    assert "521" in str(info.value.reason)


def test_jina_availability_follows_env(monkeypatch):
    monkeypatch.delenv("JINA_API_KEY", raising=False)
    assert extract.jina_available() is False

    monkeypatch.setenv("JINA_API_KEY", "test-key")
    assert extract.jina_available() is True


def test_jina_without_key_raises(monkeypatch):
    monkeypatch.delenv("JINA_API_KEY", raising=False)

    with pytest.raises(extract.ExtractFailed):
        extract.extract_jina("https://example.com")


def test_extract_local_prefers_main_text_extractor(monkeypatch):
    from backend import feeds

    html = """<html><head><title>正文标题</title></head><body>
    <header><nav><a href="/">首页导航</a><a href="/x">热门频道</a></nav></header>
    <main><article><h1>正文标题</h1>
    <p>这是一段真正的文章正文，用来验证正文提取会保留主体内容并去掉导航与页脚。</p>
    <p>第二段继续提供足够长的技术细节：检索、切片、向量化与重排流程的工程实现说明。</p>
    <p>第三段补充上下文预算、失败回退与引用来源，保证正文总长度超过两百个字符阈值。</p>
    <p>第四段继续说明工程细节：切片长度与重叠、向量检索和关键词检索融合、重排超时回退、以及引用来源在最终答案中的展示方式，确保这里的内容足够长从而不会触发整页回退。</p>
    </article></main>
    <aside class="sidebar"><p>侧边栏推荐阅读和广告链接文字</p></aside>
    <footer>页脚版权信息与友情链接</footer></body></html>"""

    class Resp:
        text = html

    monkeypatch.setattr(feeds, "http_get", lambda *a, **k: Resp())
    text, err = extract.extract_local("https://example.com/post")
    assert err == ""
    assert "真正的文章正文" in text
    assert "首页导航" not in text
    assert "侧边栏推荐阅读" not in text
    assert "页脚版权信息" not in text


def test_extract_local_falls_back_to_html_to_text(monkeypatch):
    from backend import feeds

    long_plain = "回退文本内容 " * 40

    class Resp:
        text = f"<div><p>{long_plain}</p></div>"

    monkeypatch.setattr(feeds, "http_get", lambda *a, **k: Resp())
    monkeypatch.setattr(feeds, "html_to_main_text", lambda html: "")
    text, err = extract.extract_local("https://example.com/plain")
    assert err == ""
    assert "回退文本内容" in text
    assert len(text) >= 200
