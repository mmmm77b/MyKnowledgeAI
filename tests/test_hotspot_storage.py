from datetime import datetime, timezone

from backend.adapters import RawItem
from backend import hotspot


def test_save_items_deduplicates_by_source_and_external_id(test_db, monkeypatch):
    monkeypatch.setattr(hotspot, "get_connection", test_db.get_connection)
    source = {"id": "sample"}
    item = RawItem(
        external_id="entry-1",
        title="AI 技术",
        url="https://example.com/post?utm_source=test",
        published_at=datetime.now(timezone.utc),
    )

    assert hotspot.save_items(source, [item]) == 1
    assert hotspot.save_items(source, [item]) == 0
    with test_db.get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1


def test_score_rewards_cross_source_confirmation():
    now = datetime.now(timezone.utc)
    published = now.isoformat()
    items = [
        {"id": 1, "source_id": "a", "published_at": published},
        {"id": 2, "source_id": "b", "published_at": published},
    ]

    score = hotspot._score(items, {"a": 1.0, "b": 1.0}, now, {1: 0.5, 2: 0.5})

    assert score > hotspot._score(items[:1], {"a": 1.0}, now, {1: 0.5})
