"""Agent 运行记录（agent_runs）的测试：落库、列表、详情、用户隔离、接口。"""

import pytest
from fastapi.testclient import TestClient

from backend import agent_runs
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_record_and_get_run_roundtrip(test_db):
    steps = [{"type": "tool", "tool": "search_kb", "input": "RAG", "observation": "..."},
             {"type": "final", "text": "答案"}]
    run_id = agent_runs.record_run(
        user_id=0, question="RAG 是什么", answer="答案",
        steps=steps, status="ok", max_steps=5, elapsed_ms=1234,
    )
    run = agent_runs.get_run(run_id)
    assert run["question"] == "RAG 是什么"
    assert run["answer"] == "答案"
    assert run["steps"] == steps
    assert run["elapsed_ms"] == 1234


def test_list_runs_newest_first_and_hides_steps(test_db):
    a = agent_runs.record_run(0, "q1", "a1", [{"type": "final", "text": "a1"}])
    b = agent_runs.record_run(0, "q2", "a2", [])
    runs, total = agent_runs.list_runs(limit=10)
    assert total == 2
    assert [r["id"] for r in runs] == [b, a]
    assert "steps" not in runs[0]
    assert runs[0]["step_count"] == 0
    assert runs[1]["step_count"] == 1


def test_list_runs_respects_user_scope(test_db):
    mine = agent_runs.record_run(1, "mine", "a")
    agent_runs.record_run(2, "other", "b")
    runs, total = agent_runs.list_runs(user_id=1)
    assert total == 1 and runs[0]["id"] == mine
    assert agent_runs.get_run(mine, user_id=2) is None


def test_post_agent_records_run_and_returns_run_id(client, monkeypatch):
    from backend import agent

    def fake_run(question, max_steps=5, history=None, user_id=None):
        return {"answer": "模拟答案", "steps": [{"type": "final", "text": "模拟答案"}]}

    monkeypatch.setattr(agent, "run_agent", fake_run)

    r = client.post("/agent", json={"question": "模拟问题", "max_steps": 3})

    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "模拟答案"
    assert body["run_id"] > 0
    run = client.get(f"/agent/runs/{body['run_id']}").json()
    assert run["question"] == "模拟问题"
    assert run["status"] == "ok"
    assert run["max_steps"] == 3
    assert run["steps"][0]["type"] == "final"
    assert isinstance(run["elapsed_ms"], int)


def test_agent_runs_list_and_detail_endpoints(client, monkeypatch):
    from backend import agent

    monkeypatch.setattr(agent, "run_agent",
                        lambda *a, **k: {"answer": "答案", "steps": []})
    r1 = client.post("/agent", json={"question": "问题一"})
    r2 = client.post("/agent", json={"question": "问题二"})
    assert r1.status_code == r2.status_code == 200

    listed = client.get("/agent/runs").json()
    assert listed["total"] == 2
    assert listed["runs"][0]["question"] == "问题二"
    assert "steps" not in listed["runs"][0]
    assert listed["runs"][0]["step_count"] == 0

    detail = client.get(f"/agent/runs/{r1.json()['run_id']}").json()
    assert detail["question"] == "问题一"
    assert "steps" in detail

    assert client.get("/agent/runs/999999").status_code == 404


def test_agent_runs_list_validates_limit(client):
    assert client.get("/agent/runs", params={"limit": 999}).status_code == 400
    assert client.get("/agent/runs", params={"offset": -1}).status_code == 400
