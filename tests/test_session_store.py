"""会话记忆（多轮对话）的读写测试，全部离线（用 tmp 库）。"""

from backend import session_store


def test_create_and_history_ordered(test_db):
    sid = session_store.create_session("测试会话")
    assert sid is not None

    session_store.add_message(sid, "user", "你好")
    session_store.add_message(sid, "assistant", "你好！")

    history = session_store.get_history(sid)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[0]["content"] == "你好"


def test_get_history_limits_to_recent(test_db):
    sid = session_store.create_session()
    for i in range(20):
        session_store.add_message(sid, "user", f"m{i}")

    history = session_store.get_history(sid, limit=5)
    assert len(history) == 5
    # 保留的是最近 5 条，且按时间正序
    assert history[0]["content"] == "m15"
    assert history[-1]["content"] == "m19"


def test_delete_session_cleans_messages(test_db):
    sid = session_store.create_session()
    session_store.add_message(sid, "user", "x")

    assert session_store.delete_session(sid) is True
    assert session_store.delete_session(sid) is False  # 第二次删不存在
    assert session_store.get_history(sid) == []


def test_get_history_missing_session_is_empty(test_db):
    assert session_store.get_history(999999) == []


def test_list_sessions_pagination(test_db):
    for i in range(5):
        session_store.create_session(f"会话{i}")

    all_rows = session_store.list_sessions(limit=0, offset=0)
    assert len(all_rows) == 5
    assert session_store.count_sessions() == 5

    page = session_store.list_sessions(limit=2, offset=0)
    assert len(page) == 2
    page2 = session_store.list_sessions(limit=2, offset=2)
    assert len(page2) == 2
    # 降序 + offset 不重叠
    ids = {r["id"] for r in page} | {r["id"] for r in page2}
    assert len(ids) == 4



def test_add_message_with_sources_roundtrip(test_db):
    sid = session_store.create_session()
    session_store.add_message(sid, "user", "问题")
    session_store.add_message(sid, "assistant", "回答",
                              sources=[{"chunk_id": 1, "content": "片段", "score": 0.9, "n": 1}])
    hist = session_store.get_history(sid, limit=10)
    assert hist[1]["sources"][0]["content"] == "片段"
    assert hist[0]["sources"] is None   # user 消息没有 sources


def test_add_message_without_sources(test_db):
    sid = session_store.create_session()
    session_store.add_message(sid, "assistant", "没来源")
    hist = session_store.get_history(sid)
    assert hist[0]["sources"] is None
