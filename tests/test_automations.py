"""自动化（定时研究 automations）的测试。"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import automations
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_create_list_delete(client):
    r = client.post("/automations", json={"query": "什么是 RAG？", "interval_minutes": 60})
    assert r.status_code == 200
    aid = r.json()["id"]

    lst = client.get("/automations").json()["automations"]
    assert len(lst) == 1 and lst[0]["id"] == aid

    assert client.delete(f"/automations/{aid}").status_code == 200
    assert client.get("/automations").json()["automations"] == []


def test_create_validation(client):
    assert client.post("/automations", json={"query": " "}).status_code == 400
    assert client.post("/automations", json={"query": "x", "interval_minutes": 0}).status_code == 400


def test_run_automation(monkeypatch, test_db):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "答案是 42"})
    aid = automations.create_automation(0, "q", 60)
    res = automations.run_automation(aid)
    assert res["answer"] == "答案是 42"
    row = automations.get_automation(aid)
    assert row["last_result"] == "答案是 42"
    assert row["last_run_at"]


def test_run_via_api(monkeypatch, client):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "api answer"})
    aid = client.post("/automations", json={"query": "q", "interval_minutes": 60}).json()["id"]
    r = client.post(f"/automations/{aid}/run")
    assert r.status_code == 200
    assert r.json()["answer"] == "api answer"


def test_is_due():
    now = datetime.now(timezone.utc)
    assert automations.is_due({"enabled": 1, "last_run_at": None}) is True
    assert automations.is_due({"enabled": 0, "last_run_at": None}) is False
    recent = (now - timedelta(minutes=5)).isoformat()
    assert automations.is_due({"enabled": 1, "last_run_at": recent,
                               "interval_minutes": 60}) is False
    old = (now - timedelta(minutes=120)).isoformat()
    assert automations.is_due({"enabled": 1, "last_run_at": old,
                               "interval_minutes": 60}) is True


def test_run_due(monkeypatch, test_db):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "due answer"})
    automations.create_automation(0, "q1", 60)
    ran = automations.run_due()
    assert ran == 1
    # 刚跑过 → 不再 due
    assert automations.run_due() == 0


def _fake_briefing(hours=24):
    return {
        "date": "2026-12-22",
        "hours": hours,
        "item_count": 3,
        "cluster_count": 2,
        "llm": True,
        "headline": f"近 {hours} 小时 AI 简报",
        "overview": "热点摘要",
        "key_points": ["要点一"],
        "items": [],
        "markdown": f"# 近 {hours} 小时 AI 简报\n\n热点摘要",
    }


def test_create_briefing_automation_and_validation(client):
    r = client.post("/automations", json={
        "kind": "briefing", "hours": 48, "interval_minutes": 720, "save_to_kb": True,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "briefing"
    assert body["hours"] == 48
    assert body["save_to_kb"] is True
    assert "48" in body["query"]

    lst = client.get("/automations").json()["automations"]
    assert lst[0]["kind"] == "briefing"
    assert lst[0]["hours"] == 48
    assert lst[0]["save_to_kb"] == 1

    assert client.post("/automations", json={"kind": "unknown"}).status_code == 400
    assert client.post("/automations", json={"kind": "briefing", "hours": 0}).status_code == 400
    assert client.post("/automations", json={"kind": "briefing", "hours": 721}).status_code == 400
    assert client.post("/automations", json={"kind": "qa", "query": " "}).status_code == 400


def test_run_briefing_automation_saves_and_notifies(monkeypatch, test_db):
    from backend import briefing, notifications

    seen = {}

    def fake_generate(hours=24, limit=15, use_llm=True):
        seen["hours"] = hours
        return _fake_briefing(hours)

    def fake_save(user_id, result):
        seen["saved"] = (user_id, result["headline"])
        return {"duplicate": False, "document_id": 9, "title": "t", "total_chunks": 2,
                "message": "ok", "date": result["date"]}

    monkeypatch.setattr(briefing, "generate_briefing", fake_generate)
    monkeypatch.setattr(briefing, "save_briefing_result", fake_save)

    aid = automations.create_automation(0, "AI 简报", 60, kind="briefing",
                                        hours=48, save_to_kb=1)
    res = automations.run_automation(aid)
    assert res["kind"] == "briefing"
    assert res["headline"] == "近 48 小时 AI 简报"
    assert res["answer"].startswith("# 近 48 小时 AI 简报")
    assert res["saved"]["document_id"] == 9
    assert seen == {"hours": 48, "saved": (0, "近 48 小时 AI 简报")}

    row = automations.get_automation(aid)
    assert row["last_result"].startswith("# 近 48 小时 AI 简报")
    assert row["last_run_at"]
    notes = notifications.list_notifications(user_id=0)
    assert any("定时行业简报" in n["text"] and "已保存到知识库" in n["text"] for n in notes)


def test_run_briefing_duplicate_and_without_save(monkeypatch, test_db):
    from backend import briefing, notifications

    calls = []
    monkeypatch.setattr(briefing, "generate_briefing",
                        lambda hours=24, limit=15, use_llm=True: _fake_briefing(hours))
    monkeypatch.setattr(briefing, "save_briefing_result",
                        lambda user_id, result: calls.append(user_id) or {
                            "duplicate": True, "document_id": 5, "title": "t",
                            "total_chunks": 0, "message": "dup", "date": result["date"],
                        })

    aid = automations.create_automation(0, "AI 简报", 60, kind="briefing",
                                        hours=24, save_to_kb=1)
    res = automations.run_automation(aid)
    assert res["saved"]["duplicate"] is True
    notes = notifications.list_notifications(user_id=0)
    assert any("已跳过保存" in n["text"] for n in notes)

    calls.clear()
    aid2 = automations.create_automation(0, "AI 简报2", 60, kind="briefing", hours=24)
    res2 = automations.run_automation(aid2)
    assert "saved" not in res2
    assert calls == []


def test_run_due_includes_briefing(monkeypatch, test_db):
    from backend import briefing

    monkeypatch.setattr(briefing, "generate_briefing",
                        lambda hours=24, limit=15, use_llm=True: _fake_briefing(hours))
    automations.create_automation(0, "AI 简报", 60, kind="briefing", hours=12)
    assert automations.run_due() == 1
    assert automations.run_due() == 0


def test_update_automation_fields_and_ownership(test_db):
    aid = automations.create_automation(1, "q", 60)
    row = automations.update_automation(aid, user_id=1, enabled=False, interval_minutes=120)
    assert row["enabled"] == 0 and row["interval_minutes"] == 120
    assert automations.update_automation(aid, user_id=2, enabled=True) is None
    assert automations.update_automation(99999, enabled=True) is None

    row2 = automations.update_automation(
        aid, user_id=1, save_to_kb=True, hours=48, query="新问题")
    assert row2["save_to_kb"] == 1 and row2["hours"] == 48 and row2["query"] == "新问题"
    same = automations.update_automation(aid, user_id=1)
    assert same["id"] == aid
    assert automations.update_automation(aid, user_id=2) is None


def test_patch_automation_api(client, monkeypatch, test_db):
    from backend import rag_sevice

    aid = client.post("/automations",
                      json={"query": "q", "interval_minutes": 60}).json()["id"]
    r = client.patch(f"/automations/{aid}", json={"enabled": False, "interval_minutes": 120})
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] == 0 and body["interval_minutes"] == 120
    saved = client.get("/automations").json()["automations"][0]
    assert saved["enabled"] == 0
    assert automations.is_due(saved) is False

    # 停用的任务不会被 run_due 执行
    monkeypatch.setattr(rag_sevice, "answer_question", lambda **kw: {"answer": "x"})
    assert automations.run_due() == 0

    assert client.patch(f"/automations/{aid}", json={"interval_minutes": 0}).status_code == 400
    assert client.patch(f"/automations/{aid}", json={"query": " "}).status_code == 400
    assert client.patch("/automations/99999", json={"enabled": True}).status_code == 404

    bid = client.post("/automations", json={"kind": "briefing", "hours": 24}).json()["id"]
    b = client.patch(f"/automations/{bid}", json={"hours": 72, "save_to_kb": True})
    assert b.status_code == 200
    assert b.json()["hours"] == 72 and b.json()["save_to_kb"] == 1
    assert client.patch(f"/automations/{bid}", json={"hours": 0}).status_code == 400
    b2 = client.patch(f"/automations/{bid}", json={"query": ""})
    assert b2.status_code == 200 and "72" in b2.json()["query"]


def test_automation_runs_recorded_and_listed(monkeypatch, client, test_db):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "历史答案"})
    aid = client.post("/automations",
                      json={"query": "q", "interval_minutes": 60}).json()["id"]
    assert client.post(f"/automations/{aid}/run").status_code == 200
    assert client.post(f"/automations/{aid}/run").status_code == 200

    runs = client.get(f"/automations/{aid}/runs?limit=5").json()["runs"]
    assert len(runs) == 2
    assert runs[0]["status"] == "ok" and runs[0]["result"] == "历史答案"
    assert runs[0]["kind"] == "qa" and runs[0]["elapsed_ms"] is not None
    all_runs = client.get("/automations/runs").json()["runs"]
    assert len(all_runs) == 2

    aid2 = automations.create_automation(99, "他人任务", 60)
    assert client.get(f"/automations/{aid2}/runs").status_code == 404
    assert all(r["automation_id"] == aid
               for r in client.get("/automations/runs").json()["runs"])
    assert client.get(f"/automations/{aid}/runs?limit=0").status_code == 400
    assert client.get(f"/automations/{aid}/runs?limit=101").status_code == 400
    assert client.get("/automations/99999/runs").status_code == 404


def test_delete_automation_cascades_runs(monkeypatch, client, test_db):
    from backend import rag_sevice

    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "答案"})
    aid = client.post("/automations",
                      json={"query": "q", "interval_minutes": 60}).json()["id"]
    assert client.post(f"/automations/{aid}/run").status_code == 200
    assert client.post(f"/automations/{aid}/run").status_code == 200
    assert len(automations.list_runs(automation_id=aid)) == 2

    other = automations.create_automation(99, "他人任务", 60)
    automations._record_run(other, 99, "qa", "ok", "保留", "", 10)

    assert client.delete(f"/automations/{aid}").status_code == 200
    assert automations.list_runs(automation_id=aid) == []
    assert automations.list_runs(user_id=0) == []
    assert len(automations.list_runs(automation_id=other)) == 1
    assert client.delete(f"/automations/{aid}").status_code == 404


def test_automation_runs_retention_cap(monkeypatch, test_db):
    from backend import rag_sevice

    monkeypatch.setattr(automations, "MAX_RUNS_PER_AUTOMATION", 3)
    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "答案"})
    aid = automations.create_automation(0, "q", 60)
    other = automations.create_automation(0, "q2", 60)
    automations._record_run(other, 0, "qa", "ok", "其他任务", "", 5)
    for i in range(5):
        automations._record_run(aid, 0, "qa", "ok", f"第 {i} 次", "", 10 + i)

    runs = automations.list_runs(automation_id=aid, limit=0)
    assert len(runs) == 3
    assert [r["result"] for r in runs] == ["第 4 次", "第 3 次", "第 2 次"]
    assert len(automations.list_runs(automation_id=other, limit=0)) == 1


def test_automation_run_failure_recorded(monkeypatch, test_db):
    from backend import rag_sevice

    def boom(**kw):
        raise RuntimeError("model down")

    monkeypatch.setattr(rag_sevice, "answer_question", boom)
    aid = automations.create_automation(0, "q", 60)
    with pytest.raises(RuntimeError):
        automations.run_automation(aid)
    runs = automations.list_runs(automation_id=aid)
    assert len(runs) == 1 and runs[0]["status"] == "error"
    assert "RuntimeError: model down" in runs[0]["error"]
    assert runs[0]["elapsed_ms"] is not None
    row = automations.get_automation(aid)
    assert row["last_run_at"] is None  # 失败不更新时间，下一轮仍会重试


def test_create_agent_automation_and_validation(client):
    r = client.post("/automations", json={
        "kind": "agent", "query": "总结知识库里关于 RAG 的要点", "interval_minutes": 120,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "agent"
    assert body["query"] == "总结知识库里关于 RAG 的要点"
    assert client.post("/automations", json={"kind": "agent", "query": " "}).status_code == 400
    assert client.post("/automations", json={"kind": "agent"}).status_code == 400
    assert client.post("/automations", json={"kind": "nope", "query": "x"}).status_code == 400


def test_run_agent_automation_success(monkeypatch, test_db):
    from backend import agent, notifications

    seen = {}

    def fake_run(question, **kwargs):
        seen["question"] = question
        seen.update(kwargs)
        return {
            "answer": "Agent 结果",
            "steps": [{"type": "tool"}, {"type": "answer"}],
            "status": "ok",
        }

    monkeypatch.setattr(agent, "run_agent", fake_run)
    aid = automations.create_automation(0, "总结知识库", 60, kind="agent")
    res = automations.run_automation(aid)
    assert res["kind"] == "agent"
    assert res["answer"] == "Agent 结果"
    assert res["steps"] == 2
    assert seen["question"] == "总结知识库"
    assert seen["user_id"] == 0 and seen["max_steps"] == 3 and seen["role"] == "auto"

    row = automations.get_automation(aid)
    assert row["last_result"] == "Agent 结果" and row["last_run_at"]
    notes = notifications.list_notifications(user_id=0)
    assert any("定时 Agent 任务完成" in n["text"] for n in notes)
    runs = automations.list_runs(automation_id=aid, limit=5)
    assert runs[0]["status"] == "ok"
    assert runs[0]["kind"] == "agent"
    assert runs[0]["result"] == "Agent 结果"


def test_run_agent_automation_failure_records_error(monkeypatch, test_db):
    from backend import agent, notifications

    cases = [
        ({"answer": "", "steps": [], "status": "error", "error": "boom"}, "boom"),
        ({"answer": "请确认", "steps": [], "status": "pending_approval"}, "人工审批"),
        ({"answer": "没做完", "steps": [], "status": "max_steps", "error": "max_steps"}, "max_steps"),
    ]
    for result, fragment in cases:
        monkeypatch.setattr(agent, "run_agent", lambda *a, **k: dict(result))
        aid = automations.create_automation(0, "任务", 60, kind="agent")
        with pytest.raises(RuntimeError) as exc_info:
            automations.run_automation(aid)
        assert fragment in str(exc_info.value)
        runs = automations.list_runs(automation_id=aid, limit=1)
        assert runs[0]["status"] == "error"
        assert runs[0]["kind"] == "agent"
        assert fragment in runs[0]["error"]
        row = automations.get_automation(aid)
        assert row["last_result"] is None
    assert not any("定时 Agent 任务完成" in n["text"]
                   for n in notifications.list_notifications(user_id=0))


def test_automation_failure_notifies_and_exposes_stats(monkeypatch, client, test_db):
    from backend import notifications, rag_sevice

    calls = {"n": 0}

    def fake_answer(**kw):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"answer": "成功答案"}
        raise RuntimeError("model down")

    monkeypatch.setattr(rag_sevice, "answer_question", fake_answer)
    aid = client.post("/automations", json={
        "query": "检查失败通知", "interval_minutes": 60,
    }).json()["id"]
    assert automations.run_automation(aid)["answer"] == "成功答案"
    with pytest.raises(RuntimeError):
        automations.run_automation(aid)

    items = client.get("/automations").json()["automations"]
    item = next(a for a in items if a["id"] == aid)
    assert item["last_run_status"] == "error"
    assert "RuntimeError: model down" in item["last_run_error"]
    assert item["last_run_created_at"]

    notes = notifications.list_notifications(user_id=0)
    assert any("定时研究执行失败：检查失败通知" in n["text"]
               and "RuntimeError: model down" in n["text"] for n in notes)

    stats = client.get("/automations/runs/stats").json()
    assert stats["total"] == 2 and stats["ok"] == 1 and stats["error"] == 1
    assert stats["error_rate"] == 0.5
    assert "RuntimeError: model down" in stats["last_error"]
    assert stats["last_error_at"]


def test_agent_failure_notification_label(monkeypatch, test_db):
    from backend import agent, notifications

    monkeypatch.setattr(agent, "run_agent",
                        lambda *a, **k: {"answer": "", "steps": [],
                                         "status": "error", "error": "boom"})
    aid = automations.create_automation(0, "整理任务", 60, kind="agent")
    with pytest.raises(RuntimeError):
        automations.run_automation(aid)
    notes = notifications.list_notifications(user_id=0)
    assert any("定时 Agent 任务执行失败：整理任务" in n["text"]
               and "boom" in n["text"] for n in notes)


def test_run_stats_empty_isolation_and_filter(test_db):
    assert automations.run_stats(user_id=0) == {
        "total": 0, "ok": 0, "error": 0, "error_rate": 0.0,
        "last_error": "", "last_error_at": "",
    }
    automations._record_run(1, 0, "qa", "ok", "a", "", 10)
    automations._record_run(1, 0, "qa", "error", "", "RuntimeError: x", 20)
    automations._record_run(2, 99, "qa", "error", "", "other", 30)

    mine = automations.run_stats(user_id=0)
    assert mine["total"] == 2 and mine["ok"] == 1 and mine["error"] == 1
    assert mine["error_rate"] == 0.5
    assert mine["last_error"] == "RuntimeError: x"
    assert mine["last_error_at"]
    assert automations.run_stats(user_id=99)["total"] == 1
    filtered = automations.run_stats(user_id=0, automation_id=1)
    assert filtered["total"] == 2 and filtered["error"] == 1
