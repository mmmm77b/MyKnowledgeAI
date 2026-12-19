"""站内通知（notifications）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import automations, notifications
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


def test_add_list_mark_read(test_db):
    nid = notifications.add(0, "你好")
    assert nid > 0
    assert notifications.unread_count(0) == 1
    assert notifications.mark_read(nid, user_id=0) is True
    assert notifications.unread_count(0) == 0


def test_mark_all_read(test_db):
    notifications.add(0, "a")
    notifications.add(0, "b")
    assert notifications.mark_all_read(0) == 2
    assert notifications.unread_count(0) == 0


def test_api_flow(client):
    notifications.add(0, "api 通知")
    r = client.get("/notifications")
    assert r.status_code == 200
    assert r.json()["unread"] == 1
    nid = r.json()["notifications"][0]["id"]

    assert client.post(f"/notifications/{nid}/read").status_code == 200
    assert client.get("/notifications").json()["unread"] == 0

    notifications.add(0, "again")
    assert client.post("/notifications/read-all").status_code == 200
    assert client.get("/notifications").json()["unread"] == 0


def test_automation_creates_notification(monkeypatch, test_db):
    from backend import rag_sevice
    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "答案是 42"})
    aid = automations.create_automation(0, "q", 60)
    automations.run_automation(aid)
    items = notifications.list_notifications(user_id=0)
    assert items and "答案是 42" in items[0]["text"]
