"""轻量 Prometheus 指标（backend/metrics.py）+ GET /metrics 的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import metrics
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_render_exposition_format():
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


def test_reset_clears():
    metrics.record("/x", 200, 1.0)
    metrics.reset()
    assert "mkai_requests_total{" not in metrics.render()
