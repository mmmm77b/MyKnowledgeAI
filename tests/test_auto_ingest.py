"""source.auto_ingest 开关：抓取后自动对新增候选调用 start_ingest（每轮限额）。"""

from backend import hotspot


class _Item:
    def __init__(self, i):
        self.url = f"https://example.com/{i}"
        self.title = f"title{i}"
        self.external_id = str(i)
        self.published_at = None
        self.engagement = 0
        self.summary = ""


def _configure(monkeypatch, auto, items):
    monkeypatch.setattr(hotspot, "load_config", lambda: {
        "settings": {},
        "sources": [{
            "id": "hn", "name": "HN", "weight": 1.0, "enabled": True,
            "auto_ingest": auto,
        }],
    })
    monkeypatch.setattr(hotspot, "crawl_source", lambda s, st: (items, "rss", 5, ""))
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)


def test_auto_ingest_queues_new_items(test_db, monkeypatch):
    _configure(monkeypatch, True, [_Item(1), _Item(2)])
    called = []
    monkeypatch.setattr(hotspot, "start_ingest", lambda iid, user_id=0: called.append(iid))
    hotspot.crawl_all()
    assert len(called) == 2
    assert hotspot.list_crawl_runs(1)[0]["ingested"] == 2


def test_auto_ingest_default_off(test_db, monkeypatch):
    _configure(monkeypatch, False, [_Item(1)])
    called = []
    monkeypatch.setattr(hotspot, "start_ingest", lambda iid, user_id=0: called.append(iid))
    hotspot.crawl_all()
    assert called == []


def test_auto_ingest_limit_env(test_db, monkeypatch):
    _configure(monkeypatch, True, [_Item(1), _Item(2), _Item(3)])
    monkeypatch.setenv("MKAI_AUTO_INGEST_LIMIT", "1")
    called = []
    monkeypatch.setattr(hotspot, "start_ingest", lambda iid, user_id=0: called.append(iid))
    hotspot.crawl_all()
    assert len(called) == 1


def test_direct_kb_source_ingests_all_new_items_into_space(test_db, monkeypatch):
    class _ManyItems:
        pass
    items = []
    for i in range(1, 5):
        it = _ManyItems()
        it.url = f"https://example.com/direct/{i}"
        it.title = f"direct{i}"
        it.external_id = str(i)
        it.published_at = None
        it.engagement = 0
        it.summary = ""
        items.append(it)
    monkeypatch.setattr(hotspot, "load_config", lambda: {
        "settings": {},
        "sources": [{
            "id": "hn", "name": "HN", "weight": 1.0, "enabled": True,
            "auto_ingest": True, "kb_space_id": 7,
        }],
    })
    monkeypatch.setattr(hotspot, "crawl_source", lambda s, st: (items, "rss", 5, ""))
    monkeypatch.setattr(hotspot, "record_health", lambda *a, **k: None)
    called = []
    monkeypatch.setattr(hotspot, "start_ingest",
                        lambda iid, user_id=0, space_id=0: called.append((iid, space_id)))
    hotspot.crawl_all()
    assert len(called) == 4, "直连应处理全部新增，而不是 auto_ingest 的默认 3 条上限"
    assert all(space_id == 7 for _, space_id in called)
    assert hotspot.list_crawl_runs(1)[0]["ingested"] == 4


def test_ingest_item_creates_document_in_space(test_db, monkeypatch):
    from backend import chunk_service, ingest_pipeline
    conn = hotspot.get_connection()
    try:
        cur = conn.execute("INSERT INTO spaces (user_id, name) VALUES (0, '直连空间')")
        sid = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    source = {"id": "hn"}
    hotspot.save_items(source, [_Item(99)])
    item_id = source["_last_added_ids"][0]
    monkeypatch.setattr(chunk_service, "save_document_chunks", lambda doc, text: 1)
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a: None)
    result = hotspot.ingest_item(item_id, manual_text="x" * 500, user_id=0, space_id=sid)
    conn = hotspot.get_connection()
    try:
        row = conn.execute("SELECT space_id FROM documents WHERE id = ?",
                           (result["document_id"],)).fetchone()
    finally:
        conn.close()
    assert row["space_id"] == sid
