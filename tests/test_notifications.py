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


def test_unread_count_endpoint(client):
    assert client.get("/notifications/unread-count").json() == {"unread": 0}
    a = notifications.add(0, "未读一")
    notifications.add(0, "未读二")
    other = notifications.add(5, "他人未读")
    notifications.mark_read(other, user_id=5)
    assert client.get("/notifications/unread-count").json() == {"unread": 2}
    notifications.mark_read(a, user_id=0)
    assert client.get("/notifications/unread-count").json() == {"unread": 1}


def test_api_unread_only_filter_and_delete(client):
    n1 = notifications.add(0, "未读一")
    n2 = notifications.add(0, "已读二")
    n3 = notifications.add(0, "未读三")
    assert client.post(f"/notifications/{n2}/read").status_code == 200

    r = client.get("/notifications?unread_only=true")
    assert r.status_code == 200
    items = r.json()["notifications"]
    assert [n["id"] for n in items] == [n3, n1]
    assert all(n["read"] == 0 for n in items)
    assert r.json()["unread"] == 2

    all_items = client.get("/notifications").json()["notifications"]
    assert [n["id"] for n in all_items] == [n3, n2, n1]

    assert client.delete(f"/notifications/{n1}").status_code == 200
    assert client.delete(f"/notifications/{n1}").status_code == 404
    assert client.delete("/notifications/99999").status_code == 404
    remaining = [n["id"] for n in client.get("/notifications").json()["notifications"]]
    assert n1 not in remaining and n2 in remaining and n3 in remaining


def test_api_clear_read_and_user_isolation(client):
    read_id = notifications.add(0, "已读")
    unread_id = notifications.add(0, "未读")
    notifications.mark_read(read_id, user_id=0)
    other_id = notifications.add(5, "他人已读")
    notifications.mark_read(other_id, user_id=5)

    # 不能删除/清空其他用户的通知
    assert client.delete(f"/notifications/{other_id}").status_code == 404
    r = client.delete("/notifications/read")
    assert r.status_code == 200
    assert r.json()["deleted"] == 1
    assert [n["id"] for n in notifications.list_notifications(user_id=0)] == [unread_id]
    assert any(n["id"] == other_id for n in notifications.list_notifications(user_id=5))
    assert notifications.clear_read(0) == 0


def test_delete_and_clear_read_functions(test_db):
    a = notifications.add(1, "a")
    b = notifications.add(1, "b")
    notifications.mark_read(a, user_id=1)
    assert notifications.delete_notification(a, user_id=2) is False
    assert notifications.delete_notification(a, user_id=1) is True
    notifications.mark_read(b, user_id=1)
    assert notifications.clear_read(user_id=1) == 1
    assert notifications.list_notifications(user_id=1) == []


def test_automation_creates_notification(monkeypatch, test_db):
    from backend import rag_sevice
    monkeypatch.setattr(rag_sevice, "answer_question",
                        lambda **kw: {"answer": "答案是 42"})
    aid = automations.create_automation(0, "q", 60)
    automations.run_automation(aid)
    items = notifications.list_notifications(user_id=0)
    assert items and "答案是 42" in items[0]["text"]
