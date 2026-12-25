"""适配器里的纯函数：关键词匹配、数字解析、时间窗口。

这些函数决定了"什么算 AI 内容""热度怎么算"，错了会静默影响收录质量，
所以单独钉住。
"""

from datetime import timezone

from backend import adapters


def test_keyword_match_catches_ai_glued_to_chinese():
    # 之前的 bug：\\b 把中文当 \\w，"AI技术" 里 AI 后面没有词边界，会漏
    assert adapters.keyword_match("AI技术学习", ["AI"]) is True
    assert adapters.keyword_match("AI搜索优化", ["AI"]) is True


def test_keyword_match_does_not_match_inside_english_words():
    # "said" 里含 ai，不能算命中
    assert adapters.keyword_match("he said the model is fine", ["AI"]) is False


def test_keyword_match_chinese_substring():
    assert adapters.keyword_match("大模型的部署实践", ["大模型"]) is True
    assert adapters.keyword_match("今天天气不错", ["大模型"]) is False


def test_keyword_match_empty_keywords_matches_everything():
    assert adapters.keyword_match("任意内容", []) is True


def test_to_number_handles_wans_and_commas():
    assert adapters._to_number("3.1w") == 31000
    assert adapters._to_number("1,245") == 1245
    assert adapters._to_number("2k") == 2000
    assert adapters._to_number(None) == 0
    assert adapters._to_number("乱七八糟") == 0


def test_csdn_period_converts_beijing_to_utc():
    # "2026-12-01-23" 是北京时间 23 点 → UTC 15 点
    result = adapters._csdn_period("2026-12-01-23")

    assert result is not None
    assert result.astimezone(timezone.utc).hour == 15
    assert result.astimezone(timezone.utc).day == 1


def test_csdn_period_invalid_returns_none():
    assert adapters._csdn_period("") is None
    assert adapters._csdn_period("不是时间") is None


def test_timeout_precedence_backend_over_settings():
    assert adapters._timeout({"timeout_seconds": 25}, {"timeout_seconds": 12}) == 25
    assert adapters._timeout({}, {"timeout_seconds": 12}) == 12
    assert adapters._timeout({}, {}) == 10
    assert adapters._timeout({"timeout_seconds": "bad"}, {"timeout_seconds": 12}) == 12


def test_backend_rss_limit_and_max_age_days(monkeypatch):
    sample = (
        '<?xml version="1.0"?><rss version="2.0"><channel>'
        '<item><title>Recent AI news</title><link>https://e.com/1</link>'
        '<guid>g1</guid><pubDate>Wed, 24 Dec 2026 10:00:00 GMT</pubDate></item>'
        '<item><title>Old AI news</title><link>https://e.com/2</link>'
        '<guid>g2</guid><pubDate>Wed, 01 Jan 2020 10:00:00 GMT</pubDate></item>'
        '<item><title>No date AI news</title><link>https://e.com/3</link>'
        '<guid>g3</guid></item></channel></rss>'
    ).encode("utf-8")

    class _Resp:
        content = sample

    monkeypatch.setattr(adapters, "http_get", lambda *a, **k: _Resp())
    settings = {"timeout_seconds": 10}
    assert len(adapters.backend_rss({"url": "https://e.com/feed"}, settings)) == 3
    assert len(adapters.backend_rss({"url": "https://e.com/feed", "limit": 1}, settings)) == 1
    assert len(adapters.backend_rss(
        {"url": "https://e.com/feed", "max_age_days": 30}, settings)) == 2


def test_sources_config_accepts_github_trending_impl():
    from backend import sources_config
    assert "github_trending" in sources_config.IMPLS
