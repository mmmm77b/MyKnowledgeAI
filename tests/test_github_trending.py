"""GitHub Trending 专用适配器的解析测试（用合成 HTML，不联网）。"""

from backend import adapters

SAMPLE = """
<html><body>
<article class="Box-row">
  <h2 class="h3 lh-condensed">
    <a href="/heygen-com/hyperframes"><span>heygen-com /</span> hyperframes</a>
  </h2>
  <p class="col-9 color-fg-muted my-1 tmp-pr-4">
    Open-source AI video editor.
  </p>
  <div class="f6 color-fg-muted mt-2">
    <span itemprop="programmingLanguage">TypeScript</span>
    <a href="/heygen-com/hyperframes/stargazers">102,900</a>
    <a href="/heygen-com/hyperframes/forks">9,764</a>
    <span>2,731 stars today</span>
  </div>
</article>
<article class="Box-row">
  <h2 class="h3 lh-condensed">
    <a href="/openai/skills">openai / skills</a>
  </h2>
  <p>Skills Catalog for Codex</p>
  <span itemprop="programmingLanguage">Python</span>
  <span>99 stars today</span>
</article>
</body></html>
"""


def _fake_http_get(html):
    def fake(url, timeout=10, ua=None, **kwargs):
        class R:
            text = html
            content = html.encode()
        return R()
    return fake


def test_backend_github_trending_parses_cards(monkeypatch):
    monkeypatch.setattr(adapters, "http_get", _fake_http_get(SAMPLE))

    items = adapters.backend_github_trending({"url": "https://github.com/trending", "limit": 25}, {})

    assert len(items) == 2

    first = items[0]
    assert first.title == "heygen-com/hyperframes"
    assert first.url == "https://github.com/heygen-com/hyperframes"
    assert first.engagement == 2731
    assert "Open-source AI video editor." in first.summary
    assert "TypeScript" in first.summary


def test_backend_github_trending_second_card(monkeypatch):
    monkeypatch.setattr(adapters, "http_get", _fake_http_get(SAMPLE))
    items = adapters.backend_github_trending({"url": "https://github.com/trending"}, {})
    second = items[1]
    assert second.title == "openai/skills"
    assert second.engagement == 99


def test_backend_github_trending_skips_bad_cards(monkeypatch):
    bad = '<article class="Box-row"><h2><a href="/x">no-link</a></h2></article>'
    monkeypatch.setattr(adapters, "http_get", _fake_http_get(bad))
    items = adapters.backend_github_trending({"url": "https://github.com/trending"}, {})
    assert items == []


def test_backend_registered():
    assert "github_trending" in adapters.BACKENDS
