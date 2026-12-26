"""文档更新监视：migration / URL watch / GitHub releases watch / 失败自动停。"""

import pytest
from fastapi.testclient import TestClient

from backend import document_watch
from backend.database import get_connection
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def _new_doc(title="Hello", content="hello", source_url="https://example.com/a"):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, source_url, user_id, title, status, md5) "
            "VALUES (?, ?, ?, 0, ?, 'active', ?)",
            (title + ".md", content, source_url, title,
             __import__("hashlib").md5(content.encode()).hexdigest()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def test_watch_tables_exist(test_db):
    conn = get_connection()
    try:
        names = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "document_watch" in names
        assert "document_sync_run" in names
    finally:
        conn.close()


def test_normalize_github_repo():
    assert document_watch.normalize_github_repo("django/django") == "django/django"
    assert document_watch.normalize_github_repo("https://github.com/django/django") == "django/django"
    assert document_watch.normalize_github_repo("https://github.com/django/django.git") == "django/django"
    with pytest.raises(ValueError):
        document_watch.normalize_github_repo("not-a-repo")


def test_start_document_watch_requires_source_url(test_db):
    doc_id = _new_doc(source_url=None)
    with pytest.raises(ValueError):
        document_watch.start_document_watch(doc_id, 0)


def test_url_watch_unchanged_does_not_add_document(test_db, monkeypatch):
    doc_id = _new_doc()
    watch = document_watch.start_document_watch(doc_id, 0)
    monkeypatch.setattr(document_watch, "_fetch_url_content", lambda url: ("hello", "local"))

    result = document_watch.sync_watch(watch["id"])

    assert result["status"] == "unchanged"
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
        assert conn.execute(
            "SELECT status FROM document_sync_run WHERE watch_id = ? ORDER BY id DESC LIMIT 1",
            (watch["id"],),
        ).fetchone()[0] == "unchanged"
    finally:
        conn.close()


def test_url_watch_change_adds_new_version_document(test_db, monkeypatch):
    doc_id = _new_doc()
    watch = document_watch.start_document_watch(doc_id, 0)
    monkeypatch.setattr(document_watch, "_fetch_url_content", lambda url: ("hello v2", "local"))

    from backend import chunk_service, ingest_pipeline
    called = {}

    def fake_chunks(doc, text):
        called["chunks"] = (doc, text)
        return 1

    def fake_analyze(doc, title, content, uid):
        called["analyze"] = doc

    monkeypatch.setattr(chunk_service, "save_document_chunks", fake_chunks)
    monkeypatch.setattr(ingest_pipeline, "start_analyze", fake_analyze)

    result = document_watch.sync_watch(watch["id"])

    assert result["status"] == "success"
    new_id = result["document_id"]
    assert new_id and new_id != doc_id
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 2
        new_row = conn.execute("SELECT title, content, source_url FROM documents WHERE id = ?", (new_id,)).fetchone()
        assert "更新" in new_row["title"]
        assert new_row["content"] == "hello v2"
        assert new_row["source_url"] == "https://example.com/a"
        assert conn.execute("SELECT document_id FROM document_watch WHERE id = ?", (watch["id"],)).fetchone()[0] == new_id
    finally:
        conn.close()
    assert called["chunks"][0] == new_id
    assert called["analyze"] == new_id


def test_url_watch_stops_after_five_failures(test_db, monkeypatch):
    doc_id = _new_doc()
    watch = document_watch.start_document_watch(doc_id, 0)
    monkeypatch.setattr(document_watch, "_fetch_url_content",
                        lambda url: (_ for _ in ()).throw(RuntimeError("boom")))
    statuses = [document_watch.sync_watch(watch["id"])["status"] for _ in range(5)]
    assert statuses == ["failed", "failed", "failed", "failed", "stopped"]
    conn = get_connection()
    try:
        row = conn.execute("SELECT enabled, fail_count, next_sync_at FROM document_watch WHERE id = ?",
                           (watch["id"],)).fetchone()
        assert row["enabled"] == 0 and row["fail_count"] == 5 and row["next_sync_at"] is None
    finally:
        conn.close()


def _release(rid, tag, body="notes"):
    return {
        "id": rid, "tag_name": tag, "name": tag, "body": body,
        "html_url": f"https://github.com/acme/demo/releases/tag/{tag}",
        "published_at": "2026-12-25T12:00:00Z", "draft": False, "prerelease": False,
    }


def test_github_watch_initial_then_new_release(test_db, monkeypatch):
    from backend import chunk_service, ingest_pipeline
    monkeypatch.setattr(chunk_service, "save_document_chunks", lambda doc, text: 1)
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a: None)
    state = {"releases": [_release(2, "v2", "v2 notes")]}
    monkeypatch.setattr(document_watch, "_fetch_github_releases", lambda repo: state["releases"])

    watch = document_watch.start_github_watch("https://github.com/acme/demo", 0)
    first = document_watch.sync_watch(watch["id"])
    assert first["status"] == "success"
    assert get_connection().execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1

    again = document_watch.sync_watch(watch["id"])
    assert again["status"] == "unchanged"

    state["releases"] = [_release(3, "v3", "v3 notes"), _release(2, "v2", "v2 notes")]
    second = document_watch.sync_watch(watch["id"])
    assert second["status"] == "success"
    conn = get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 2
        row = conn.execute("SELECT title, content FROM documents ORDER BY id DESC LIMIT 1").fetchone()
        assert "v3" in row["title"] and "v3 notes" in row["content"]
    finally:
        conn.close()


def test_document_watch_api_basic(client, test_db):
    doc_id = _new_doc()
    r = client.post(f"/documents/{doc_id}/watch")
    assert r.status_code == 200
    watch = r.json()["watch"]
    assert watch["source_type"] == "url" and watch["enabled"] is True
    assert client.get(f"/documents/{doc_id}/watch").json()["watch"]["id"] == watch["id"]
    assert client.get("/watches").json()["watches"][0]["id"] == watch["id"]


def test_watch_space_column_exists(test_db):
    conn = get_connection()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(document_watch)")]
    finally:
        conn.close()
    assert "space_id" in cols


def _new_space(name="研究空间"):
    conn = get_connection()
    try:
        cur = conn.execute("INSERT INTO spaces (user_id, name) VALUES (0, ?)", (name,))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def test_url_data_source_first_sync_creates_document_in_space(test_db, monkeypatch):
    from backend import chunk_service, ingest_pipeline
    sid = _new_space()
    called = {}
    monkeypatch.setattr(document_watch, "_fetch_url_content", lambda url: ("hello source", "local"))
    monkeypatch.setattr(chunk_service, "save_document_chunks",
                        lambda doc, text: called.setdefault("chunks", (doc, text)) and 1)
    monkeypatch.setattr(ingest_pipeline, "start_analyze",
                        lambda doc, title, content, uid: called.setdefault("analyze", doc))

    watch = document_watch.start_url_watch(
        "https://example.com/a", 0, interval_minutes=30, space_id=sid, title="Example 页面"
    )
    assert watch["source_type"] == "url" and watch["space_id"] == sid
    assert watch["document_id"] is None and watch["enabled"] is True

    result = document_watch.sync_watch(watch["id"])
    assert result["status"] == "success"
    new_id = result["document_id"]
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT title, content, source_url, space_id, enrich FROM documents WHERE id = ?",
            (new_id,),
        ).fetchone()
        assert row["title"] == "Example 页面"
        assert row["content"] == "hello source"
        assert row["source_url"] == "https://example.com/a"
        assert row["space_id"] == sid
        assert conn.execute("SELECT document_id, content_hash FROM document_watch WHERE id = ?",
                            (watch["id"],)).fetchone()["document_id"] == new_id
    finally:
        conn.close()
    assert called["chunks"][0] == new_id
    assert called["analyze"] == new_id


def test_url_data_source_change_adds_version_same_space(test_db, monkeypatch):
    from backend import chunk_service, ingest_pipeline
    sid = _new_space()
    monkeypatch.setattr(chunk_service, "save_document_chunks", lambda doc, text: 1)
    monkeypatch.setattr(ingest_pipeline, "start_analyze", lambda *a: None)
    body = {"text": "v1"}
    monkeypatch.setattr(document_watch, "_fetch_url_content", lambda url: (body["text"], "local"))
    watch = document_watch.start_url_watch("https://example.com/change", 0, space_id=sid)
    first = document_watch.sync_watch(watch["id"])
    body["text"] = "v2 changed"
    second = document_watch.sync_watch(watch["id"])
    assert first["status"] == "success" and second["status"] == "success"
    assert second["document_id"] != first["document_id"]
    conn = get_connection()
    try:
        row = conn.execute("SELECT title, space_id FROM documents WHERE id = ?",
                           (second["document_id"],)).fetchone()
        assert "更新" in row["title"] and row["space_id"] == sid
    finally:
        conn.close()


def test_url_watch_api_and_github_space(client, test_db, monkeypatch):
    monkeypatch.setattr(document_watch, "kick", lambda: True)
    sid = _new_space()
    r = client.post("/watches/url", json={
        "url": "https://example.com/data", "interval_minutes": 60,
        "space_id": sid, "title": "Example",
    })
    assert r.status_code == 200
    watch = r.json()["watch"]
    assert watch["source_type"] == "url" and watch["space_id"] == sid
    assert watch["interval_minutes"] == 60 and watch["enabled"] is True
    bad = client.post("/watches/url", json={"url": "ftp://bad"})
    assert bad.status_code == 400
    g = client.post("/watches/github", json={"repo": "acme/demo", "space_id": sid})
    assert g.status_code == 200 and g.json()["watch"]["space_id"] == sid
