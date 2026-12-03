"""热点的纯函数：URL 规范化、指纹、按源归一化。

去重和排序都建立在这些函数上，错一个就会重复入库或排序失真。
"""

from datetime import datetime, timedelta, timezone

from backend import hotspot


def test_normalize_url_strips_tracking_and_fragment():
    noisy = hotspot.normalize_url("https://Example.com/Post/?utm_source=x&id=7#frag")
    clean = hotspot.normalize_url("https://example.com/Post?id=7")

    assert noisy == clean
    assert noisy == "https://example.com/Post?id=7"


def test_url_hash_matches_for_equivalent_urls():
    assert hotspot.url_hash("https://e.com/a?utm_medium=1") == hotspot.url_hash("https://e.com/a")


def test_url_hash_differs_for_different_paths():
    assert hotspot.url_hash("https://e.com/a") != hotspot.url_hash("https://e.com/b")


def test_simhash_close_for_similar_titles():
    a = hotspot.simhash("GPT-6 发布：多模态能力大幅提升")
    b = hotspot.simhash("GPT-6 发布，多模态能力大幅提升")
    other = hotspot.simhash("今天天气很好适合出门散步")

    assert hotspot.hamming(a, a) == 0
    assert hotspot.hamming(a, b) < hotspot.hamming(a, other)


def test_engagement_normalized_per_source():
    rows = [
        {"id": 1, "source_id": "csdn", "engagement": 20000},
        {"id": 2, "source_id": "csdn", "engagement": 1000},
        {"id": 3, "source_id": "arxiv", "engagement": 0},
    ]

    normalized = hotspot._normalize_engagement(rows)

    # 本源最高值归一化到 1.0，同源较低值在 0~1 之间
    assert normalized[1] == 1.0
    assert 0 < normalized[2] < 1.0
    # 没有互动数据的源给中性先验
    assert normalized[3] == hotspot.NEUTRAL_ENGAGEMENT


def test_score_rewards_recency():
    now = datetime.now(timezone.utc)
    fresh = (now - timedelta(hours=1)).isoformat()
    stale = (now - timedelta(hours=72)).isoformat()

    fresh_score = hotspot._score(
        [{"id": 1, "source_id": "a", "published_at": fresh}], {"a": 1.0}, now, {1: 0.5}
    )
    stale_score = hotspot._score(
        [{"id": 2, "source_id": "a", "published_at": stale}], {"a": 1.0}, now, {2: 0.5}
    )

    assert fresh_score > stale_score


def test_score_rewards_source_weight():
    now = datetime.now(timezone.utc)
    published = now.isoformat()
    items = [{"id": 1, "source_id": "a", "published_at": published}]

    low = hotspot._score(items, {"a": 0.5}, now, {1: 0.5})
    high = hotspot._score(items, {"a": 2.0}, now, {1: 0.5})

    assert high > low
