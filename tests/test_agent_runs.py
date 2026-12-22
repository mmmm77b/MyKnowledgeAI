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

    def fake_run(question, max_steps=5, history=None, user_id=None, role="auto"):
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


def test_list_runs_filters_status_and_role(test_db):
    agent_runs.record_run(0, "q1", "a", [], status="ok", role="general")
    agent_runs.record_run(0, "q2", "", [], status="error", role="coder")
    agent_runs.record_run(0, "q3", "a", [], status="ok", role="multi")
    runs, total = agent_runs.list_runs(status="error")
    assert total == 1 and runs[0]["question"] == "q2"
    runs, total = agent_runs.list_runs(role="multi")
    assert total == 1 and runs[0]["question"] == "q3"
    runs, total = agent_runs.list_runs(status="ok", role="general")
    assert total == 1 and runs[0]["question"] == "q1"
    runs, total = agent_runs.list_runs(user_id=0, status="ok", role="multi")
    assert total == 1 and runs[0]["question"] == "q3"
    runs, total = agent_runs.list_runs(status="max_steps")
    assert total == 0 and runs == []


def test_agent_runs_list_filter_endpoint_and_validation(client):
    agent_runs.record_run(0, "q1", "a", [], status="ok", role="general")
    agent_runs.record_run(0, "q2", "", [], status="error", role="coder")
    r = client.get("/agent/runs", params={"status": "error"})
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["runs"][0]["question"] == "q2"
    r = client.get("/agent/runs", params={"role": "coder"})
    assert r.status_code == 200
    assert r.json()["total"] == 1
    r = client.get("/agent/runs", params={"status": "ok", "role": "coder"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get("/agent/runs", params={"status": "bogus"}).status_code == 400
    assert client.get("/agent/runs", params={"role": "bogus"}).status_code == 400


def test_record_run_keeps_failed_status(test_db):
    rid = agent_runs.record_run(0, "q", "", [], status="error", error="model_error",
                                elapsed_ms=500)
    run = agent_runs.get_run(rid)
    assert run["status"] == "error"
    assert run["error"] == "model_error"


def test_stats_computes_success_rate_and_averages(test_db):
    agent_runs.record_run(0, "q1", "a1", [{"type": "final", "text": "a1"}],
                          status="ok", elapsed_ms=1000)
    agent_runs.record_run(0, "q2", "a2", [{"type": "tool", "tool": "search_kb"},
                                          {"type": "final", "text": "a2"}],
                          status="ok", elapsed_ms=3000)
    agent_runs.record_run(0, "q3", "", [], status="error", error="model_error",
                          elapsed_ms=2000)

    s = agent_runs.stats()

    assert s["total"] == 3
    assert s["ok"] == 2
    assert s["failed"] == 1
    assert s["success_rate"] == 0.6667
    assert s["avg_elapsed_ms"] == 2000
    assert s["avg_steps"] == 1.0


def test_stats_isolated_by_user(test_db):
    agent_runs.record_run(1, "mine", "a", [], status="ok", elapsed_ms=100)
    agent_runs.record_run(2, "other", "b", [], status="error", elapsed_ms=900)
    s = agent_runs.stats(user_id=1)
    assert s["total"] == 1 and s["ok"] == 1 and s["success_rate"] == 1.0


def test_stats_empty_returns_zero():
    assert agent_runs.stats(user_id=999999) == {
        "total": 0, "ok": 0, "failed": 0, "success_rate": 0.0,
        "avg_elapsed_ms": None, "avg_steps": None,
    }


def test_post_agent_records_max_steps_status(client, monkeypatch):
    """步数用尽不是成功完成：要记为 max_steps。"""
    from backend import agent

    monkeypatch.setattr(agent, "run_agent", lambda *a, **k: {
        "answer": "抱歉，我在限定步骤内没能得出答案",
        "steps": [{"type": "tool", "tool": "search_kb"}],
        "status": "max_steps", "error": "max_steps",
    })

    body = client.post("/agent", json={"question": "复杂问题", "max_steps": 2}).json()

    run = client.get(f"/agent/runs/{body['run_id']}").json()
    assert run["status"] == "max_steps"
    assert run["error"] == "max_steps"


def test_post_agent_exception_still_records_error_run(client, monkeypatch):
    """run_agent 抛异常时：接口 500，但失败运行也要落库用于评估。"""
    from backend import agent

    def boom(*a, **k):
        raise RuntimeError("graph exploded")

    monkeypatch.setattr(agent, "run_agent", boom)

    r = client.post("/agent", json={"question": "会失败的问题"})
    assert r.status_code == 500

    listed = client.get("/agent/runs").json()
    assert listed["total"] == 1
    run = listed["runs"][0]
    assert run["status"] == "error"
    assert "graph exploded" in run["error"]
    assert run["question"] == "会失败的问题"


def test_agent_stats_endpoint(client, monkeypatch):
    from backend import agent

    seq = iter([
        {"answer": "a", "steps": [{"type": "final", "text": "a"}], "status": "ok"},
        {"answer": "b", "steps": [], "status": "error", "error": "model_error"},
    ])
    monkeypatch.setattr(agent, "run_agent", lambda *a, **k: next(seq))

    client.post("/agent", json={"question": "q1"})
    client.post("/agent", json={"question": "q2"})
    s = client.get("/agent/runs/stats").json()

    assert s["total"] == 2 and s["ok"] == 1 and s["failed"] == 1
    assert s["success_rate"] == 0.5
    assert isinstance(s["avg_elapsed_ms"], int)


def test_agent_endpoint_forwards_with_plan_and_saves_plan_step(client, monkeypatch):
    from backend import agent
    seen = {}

    def fake_run(q, max_steps=5, history=None, user_id=None, with_plan=False, role="auto"):
        seen["with_plan"] = with_plan
        return {
            "answer": "完成",
            "plan": ["先搜", "后答"],
            "steps": [{"type": "plan", "steps": ["先搜", "后答"]}, {"type": "final", "text": "完成"}],
            "status": "ok",
        }

    monkeypatch.setattr(agent, "run_agent", fake_run)
    r = client.post("/agent", json={"question": "q", "with_plan": True})
    assert r.status_code == 200
    assert seen["with_plan"] is True
    rid = r.json()["run_id"]
    saved = client.get(f"/agent/runs/{rid}").json()
    assert saved["steps"][0] == {"type": "plan", "steps": ["先搜", "后答"]}


def test_agent_session_memory_persists_and_passes_history(client, monkeypatch):
    """带 session_id 时：问题与回答写入会话，下一轮把历史传给 Agent。"""
    from backend import agent, main as main_module, session_store

    monkeypatch.setattr(main_module, "_generate_title", lambda *a, **k: None)
    seen = []

    def fake_run(q, max_steps=5, history=None, user_id=None, with_plan=False, role="auto"):
        seen.append(history)
        return {"answer": "回答-" + q, "steps": [{"type": "final", "text": "ok"}],
                "status": "ok"}

    monkeypatch.setattr(agent, "run_agent", fake_run)
    sid = session_store.create_session(title="多轮", user_id=0)

    assert client.post("/agent", json={"question": "第一问", "session_id": sid}).status_code == 200
    assert seen[0] is None

    assert client.post("/agent", json={"question": "第二问", "session_id": sid}).status_code == 200
    assert seen[1] == [
        {"role": "user", "content": "第一问"},
        {"role": "assistant", "content": "回答-第一问"},
    ]
    msgs = session_store.get_history(sid)
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[-1]["content"] == "回答-第二问"


def test_agent_session_skips_failed_answer(client, monkeypatch):
    """非 ok 状态的兜底答案不写回会话，避免污染后续上下文。"""
    from backend import agent, main as main_module, session_store

    monkeypatch.setattr(main_module, "_generate_title", lambda *a, **k: None)
    monkeypatch.setattr(agent, "run_agent", lambda *a, **k: {
        "answer": "调用模型失败", "steps": [], "status": "error", "error": "model_error"})

    sid = session_store.create_session(title="失败", user_id=0)
    r = client.post("/agent", json={"question": "失败问题", "session_id": sid})
    assert r.status_code == 200
    assert session_store.get_history(sid) == [
        {"role": "user", "content": "失败问题", "sources": None}
    ]


def test_agent_session_rejects_other_users_session(client):
    from backend import session_store

    sid = session_store.create_session(title="别人的", user_id=99)
    r = client.post("/agent", json={"question": "q", "session_id": sid})
    assert r.status_code == 404


def test_agent_without_session_id_stays_stateless(client, monkeypatch):
    from backend import agent, session_store

    monkeypatch.setattr(agent, "run_agent",
                        lambda *a, **k: {"answer": "a", "steps": [], "status": "ok"})
    assert client.post("/agent", json={"question": "q"}).status_code == 200
    assert session_store.count_sessions() == 0


def test_continue_run_passes_history_and_records_new_run(client, monkeypatch):
    from backend import agent, agent_runs

    rid = agent_runs.record_run(
        0, "上一轮问题", "上一轮答案",
        [{"type": "tool", "tool": "search_kb", "input": "RAG", "observation": "检索增强"}],
        status="max_steps", elapsed_ms=1000,
    )
    seen = {}

    def fake_run(q, max_steps=5, history=None, user_id=None, with_plan=False, role="auto"):
        seen.update({"q": q, "history": history, "with_plan": with_plan})
        return {"answer": "新答案", "steps": [{"type": "final", "text": "新答案"}], "status": "ok"}

    monkeypatch.setattr(agent, "run_agent", fake_run)
    r = client.post(f"/agent/runs/{rid}/continue", json={"with_plan": True})

    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "新答案"
    assert body["resumed_from"] == rid
    assert seen["q"] == "请基于以上进展继续完成原任务，并给出最终答案。"
    assert seen["with_plan"] is True
    history_text = seen["history"][0]["content"]
    assert "上一轮问题" in history_text and "search_kb(RAG)" in history_text
    saved = client.get(f"/agent/runs/{body['run_id']}").json()
    assert saved["id"] != rid
    assert saved["answer"] == "新答案"
    assert saved["question"] == seen["q"]


def test_continue_run_custom_question_and_validation(client, monkeypatch):
    from backend import agent, agent_runs

    rid = agent_runs.record_run(0, "q", "a", [])
    other = agent_runs.record_run(99, "别人的", "b", [])
    monkeypatch.setattr(agent, "run_agent",
                        lambda *a, **k: {"answer": "x", "steps": [], "status": "ok"})

    r = client.post(f"/agent/runs/{rid}/continue", json={"question": "只补充总结"})
    assert r.status_code == 200
    assert client.get(f"/agent/runs/{r.json()['run_id']}").json()["question"] == "只补充总结"
    assert client.post("/agent/runs/999999/continue", json={}).status_code == 404
    assert client.post(f"/agent/runs/{other}/continue", json={}).status_code == 404
    assert client.post(f"/agent/runs/{rid}/continue", json={"max_steps": 99}).status_code == 400
