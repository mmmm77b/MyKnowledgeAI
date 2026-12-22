"""轻量 Prometheus 指标（backend/metrics.py）+ GET /metrics 的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import metrics
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_render_exposition_format(test_db):
    metrics.reset()
    metrics.record("/health", 200, 0.01)
    metrics.record("/health", 200, 0.02)
    metrics.record("/docs", 404, 0.0)
    text = metrics.render()
    assert "# TYPE mkai_requests_total counter" in text
    assert 'mkai_requests_total{path="/health",status="200"} 2' in text
    assert 'mkai_requests_total{path="/docs",status="404"} 1' in text
    assert "mkai_uptime_seconds " in text


def test_metrics_endpoint(client):
    metrics.reset()
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "mkai_requests_total" in r.text
    assert r.headers["content-type"].startswith("text/plain")


def test_request_recorded_after_traffic(client):
    metrics.reset()
    client.get("/health")
    r = client.get("/metrics")
    assert 'path="/health"' in r.text


def test_reset_clears(test_db):
    metrics.record("/x", 200, 1.0)
    metrics.reset()
    assert "mkai_requests_total{" not in metrics.render()


def test_business_metrics_endpoint_counts(client, test_db):
    metrics.reset()
    conn = test_db.get_connection()
    try:
        conn.execute(
            "INSERT INTO documents (user_id, filename, title, content) "
            "VALUES (0, 'a.md', 'A', 'x')")
        conn.execute(
            "INSERT INTO documents (user_id, filename, title, content) "
            "VALUES (0, 'b.md', 'B', 'y')")
        conn.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (1, 0, 'c1')")
        conn.execute(
            "INSERT INTO agent_runs (user_id, question, status) VALUES (0, 'q1', 'ok')")
        conn.execute(
            "INSERT INTO agent_runs (user_id, question, status) VALUES (0, 'q2', 'error')")
        conn.execute(
            "INSERT INTO notifications (user_id, text, read) VALUES (0, 'n1', 0)")
        conn.execute(
            "INSERT INTO notifications (user_id, text, read) VALUES (0, 'n2', 1)")
        conn.execute(
            "INSERT INTO learning_attempts (user_id, topic, level, question, "
            "selected_index, answer_index, correct) "
            "VALUES (0, 'RAG', 'beginner', 'q', 0, 0, 1)")
        conn.execute(
            "INSERT INTO learning_plans (user_id, topic, level, title, goal, steps) "
            "VALUES (0, 'RAG', 'beginner', 't', 'g', '[]')")
        conn.execute(
            "INSERT INTO automation_runs (automation_id, user_id, kind, status) "
            "VALUES (1, 0, 'qa', 'ok')")
        conn.execute(
            "INSERT INTO mcp_call_logs (kind, name, args, ok, elapsed_ms) "
            "VALUES ('tool', 'search_kb', '{}', 1, 10)")
        conn.execute(
            "INSERT INTO agent_approvals (user_id, tool, args, state, status) "
            "VALUES (0, 'save_note', '{}', 'pending', 'pending')")
        conn.execute(
            "INSERT INTO memories (user_id, content) VALUES (0, '偏好简洁')")
        conn.execute(
            "INSERT INTO spaces (user_id, name) VALUES (0, 'RAG 专题')")
        conn.commit()
    finally:
        conn.close()

    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    text = r.text
    assert "mkai_documents 2" in text
    assert "mkai_chunks 1" in text
    assert "mkai_agent_runs 2" in text
    assert 'mkai_agent_runs_by_status{status="ok"} 1' in text
    assert 'mkai_agent_runs_by_status{status="error"} 1' in text
    assert "mkai_notifications 2" in text
    assert "mkai_notifications_unread 1" in text
    assert "mkai_learning_attempts 1" in text
    assert "mkai_learning_plans 1" in text
    assert "mkai_automation_runs 1" in text
    assert "mkai_mcp_calls 1" in text
    assert "mkai_agent_approvals_pending 1" in text
    assert "mkai_memories 1" in text
    assert "mkai_spaces 1" in text
    assert "# TYPE mkai_documents gauge" in text
    assert "mkai_schema_version" in text
    # 原有 HTTP/检索指标仍在
    assert "mkai_requests_total" in text and "mkai_uptime_seconds" in text


def test_business_metrics_empty_db(test_db):
    data = metrics.collect_business_metrics()
    assert data["mkai_documents"] == 0
    assert data["mkai_agent_runs"] == 0
    assert data["mkai_agent_runs_by_status"] == {}
    assert data["mkai_spaces"] == 0
    assert data["mkai_schema_version"] >= 24
    text = metrics.render()
    assert text.endswith("\n")
    assert "mkai_documents 0" in text
    assert "# HELP mkai_documents" in text
