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
