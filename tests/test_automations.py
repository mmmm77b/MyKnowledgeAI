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
