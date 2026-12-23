"""收录质量指标（metrics.collect_ingest_quality / /metrics/quality / Prometheus 文本）。"""

from fastapi.testclient import TestClient

from backend import metrics
from backend.database import get_connection
from backend.main import app


def _seed_quality_data():
    conn = get_connection()
    try:
        docs = [
            ("a.txt", "甲" * 100, "active"),
            ("b.txt", "乙" * 500, "pending"),
            ("c.txt", "丙" * 1999, "skipped"),
            ("d.txt", "丁" * 2000, "active"),
            ("e.txt", "戊" * 9999, "active"),
            ("f.txt", "己" * 10000, "active"),
        ]
        for filename, content, status in docs:
            conn.execute(
                "INSERT INTO documents (filename, content, status) VALUES (?, ?, ?)",
                (filename, content, status),
            )
        conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, "
            "published_at, document_id) "
            "VALUES ('hn', '1', 'A', 'https://example.com/a', 'h1', "
            "'2026-12-23T00:00:00+00:00', 1)"
        )
        conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, "
            "published_at, document_id) "
            "VALUES ('hn', '2', 'A2', 'https://example.com/a2', 'h2', "
            "'2026-12-23T00:00:00+00:00', 1)"
        )
        conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, "
            "published_at, document_id) "
            "VALUES ('hn', '3', 'B', 'https://example.com/b', 'h3', "
            "'2026-12-23T00:00:00+00:00', 2)"
        )
        conn.execute(
            "INSERT INTO items (source_id, external_id, title, url, url_hash, "
            "published_at, document_id) "
            "VALUES ('hn', '4', 'C', 'https://example.com/c', 'h4', "
            "'2026-12-23T00:00:00+00:00', NULL)"
        )
        conn.execute(
            "UPDATE crawl_status SET running = 0, finished_at = ?, sources = ? WHERE id = 1",
            (
                "2026-12-23T10:00:00+00:00",
                '[{"id":"a","ok":true},{"id":"b","ok":false},{"id":"c","ok":true}]',
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_collect_ingest_quality_empty_db(test_db):
    data = metrics.collect_ingest_quality()

    assert data["crawl"] == {"ok": 0, "failed": 0, "finished_at": None}
    assert data["length_distribution"] == {
        "lt500": 0, "500_2000": 0, "2000_10000": 0, "gte_10000": 0,
    }
    assert data["average_length"] == 0.0
    assert data["documents_total"] == 0
    assert data["ingested_items"] == 0
    assert data["duplicate_items"] == 0
    assert data["duplicate_rate"] == 0.0
    assert data["noise_documents"] == 0
    assert data["noise_rate"] == 0.0


def test_collect_ingest_quality_counts_distribution_duplicate_noise(test_db):
    _seed_quality_data()

    data = metrics.collect_ingest_quality()

    assert data["crawl"] == {
        "ok": 2,
        "failed": 1,
        "finished_at": "2026-12-23T10:00:00+00:00",
    }
    assert data["length_distribution"] == {
        "lt500": 1, "500_2000": 2, "2000_10000": 2, "gte_10000": 1,
    }
    assert data["documents_total"] == 6
    assert data["average_length"] == 4099.7
    assert data["ingested_items"] == 3
    assert data["duplicate_items"] == 1
    assert data["duplicate_rate"] == 0.3333
    assert data["noise_documents"] == 1
    assert data["noise_rate"] == 0.1667


def test_metrics_render_includes_quality_gauges(test_db):
    _seed_quality_data()

    text = metrics.render()

    assert "mkai_crawl_last_sources_ok 2" in text
    assert "mkai_crawl_last_sources_failed 1" in text
    assert 'mkai_documents_content_length{bucket="lt500"} 1' in text
    assert 'mkai_documents_content_length{bucket="500_2000"} 2' in text
    assert 'mkai_documents_content_length{bucket="2000_10000"} 2' in text
    assert 'mkai_documents_content_length{bucket="gte_10000"} 1' in text
    assert "mkai_documents_avg_length 4099.7" in text
    assert "mkai_duplicate_rate 0.3333" in text
    assert "mkai_noise_rate 0.1667" in text


def test_metrics_quality_endpoint(test_db):
    _seed_quality_data()

    with TestClient(app) as client:
        r = client.get("/metrics/quality")
        prom = client.get("/metrics")

    assert r.status_code == 200
    body = r.json()
    assert body["crawl"]["ok"] == 2 and body["crawl"]["failed"] == 1
    assert body["length_distribution"]["lt500"] == 1
    assert body["duplicate_rate"] == 0.3333
    assert body["noise_rate"] == 0.1667
    assert prom.status_code == 200
    assert "mkai_noise_rate 0.1667" in prom.text
