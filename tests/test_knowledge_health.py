"""知识库健康度 /knowledge/health 的测试。"""

import json

from fastapi.testclient import TestClient

from backend.database import get_connection
from backend.main import app


def test_knowledge_health_counts(test_db):
    with TestClient(app) as client:
        conn = get_connection()
        try:
            cur = conn.execute(
                "INSERT INTO documents (filename, content, user_id, status, enrich, parse_meta) "
                "VALUES ('a.md', 'x', 0, 'active', 'pending', ?)",
                (json.dumps({"warnings": ["x"]}),),
            )
            doc_id = cur.lastrowid
            conn.execute(
                "INSERT INTO documents (filename, content, user_id, status, enrich, enrich_error) "
                "VALUES ('b.md', 'y', 0, 'skipped', 'error', 'boom')"
            )
            conn.execute(
                "INSERT INTO chunks (document_id, chunk_index, content, vector_status) "
                "VALUES (?, 0, 'x', 'ok'), (?, 1, 'y', 'missing')",
                (doc_id, doc_id),
            )
            conn.commit()
        finally:
            conn.close()
        r = client.get("/knowledge/health")
    assert r.status_code == 200
    d = r.json()
    assert d["documents"] == 2
    assert d["by_status"]["skipped"] == 1
    assert d["by_enrich"]["pending"] == 1
    assert d["chunks"] == 2 and d["missing_vectors"] == 1
    assert d["parse_warning_docs"] == 1
    assert "watch_enabled" in d
    assert d["warning_items"][0]["document_id"] == doc_id
    assert d["warning_items"][0]["warnings"] == ["x"]
    assert d["failed_items"][0]["error"] == "boom"
    assert d["missing_vector_items"][0]["document_id"] == doc_id
    assert d["missing_vector_items"][0]["count"] == 1
