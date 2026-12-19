"""检索埋点（metrics.record_retrieval / retrieval_stats）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import metrics
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_record_retrieval_accumulates():
    metrics.reset()
    metrics.record_retrieval(0.5, returned=3, rerank_used=True, rerank_changed=True,
                             detail={"last_query": "q"})
    assert metrics.retrieval_stats()["last"]["last_query"] == "q"
    metrics.record_retrieval(0.3, returned=1)
    s = metrics.retrieval_stats()
    assert s["calls"] == 2
    assert abs(s["avg_seconds"] - 0.4) < 0.01
    assert s["rerank_calls"] == 1
    assert s["rerank_changed_top1"] == 1
    assert s["last"]["last_query"] == "q"   # 无 detail 的调用不清空 last


def test_metrics_render_has_retrieval_counters():
    metrics.reset()
    metrics.record_retrieval(0.1, returned=2)
    text = metrics.render()
    assert "mkai_retrieval_calls_total 1" in text
    assert "mkai_retrieval_seconds_sum" in text
    assert "mkai_rerank_calls_total" in text


def test_retrieval_metrics_endpoint(client):
    metrics.reset()
    metrics.record_retrieval(0.2, returned=2)
    r = client.get("/metrics/retrieval")
    assert r.status_code == 200
    assert r.json()["calls"] == 1


def test_hybrid_search_records_metrics(monkeypatch):
    from backend import hybrid_search as hs
    metrics.reset()
    monkeypatch.setattr(hs, "keyword_search",
                        lambda q, top_k=5, user_id=None: [])
    monkeypatch.setattr(hs, "vector_search",
                        lambda q, top_k=5, user_id=None: [
                            {"chunk_id": 1, "document_id": 1, "chunk_index": 0,
                             "content": "x", "score": 0.9}])
    out = hs.hybrid_search("q", top_k=1)
    assert out and out[0]["chunk_id"] == 1
    s = metrics.retrieval_stats()
    assert s["calls"] == 1
    assert s["last"]["returned"] == 1
