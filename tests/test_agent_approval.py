"""Agent 工具权限确认（审批挂起 / 允许 / 拒绝 / 设置项）的测试。"""

import pytest
from fastapi.testclient import TestClient

from backend import agent, agent_approvals, app_settings
from backend.main import app
from backend.tools import Tool


@pytest.fixture
def client(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "app_settings.json")
    with TestClient(app) as c:
        yield c


def _mcp_tool(calls):
    def _fn(args):
        calls.append(args)
        return "file content"

    return Tool(name="mcp__fs__read_file", desc="读文件",
                schema={"type": "object"}, fn=_fn, source="mcp:fs")


def _fake_chat_sequence(monkeypatch, tool_name="mcp__fs__read_file"):
    def fake_chat(messages, tools):
        last = messages[-1].get("content") or ""
        if last.startswith("Observation:"):
            if "用户拒绝" in last:
                return {"tool_calls": [], "content": "好的，不执行该工具"}
            return {"tool_calls": [], "content": "读完了"}
        return {"tool_calls": [{"name": tool_name, "arguments": {"path": "a.txt"}}],
                "content": ""}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat)


def test_approval_patterns(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(app_settings, "CONFIG_PATH", tmp_path / "s.json")
    monkeypatch.delenv("MKAI_AGENT_APPROVAL_TOOLS", raising=False)

    assert agent._requires_approval("mcp__fs__read_file") is True
    assert agent._requires_approval("search_kb") is False

    monkeypatch.setenv("MKAI_AGENT_APPROVAL_TOOLS", "remember, search_kb")
    assert agent._requires_approval("remember") is True
    assert agent._requires_approval("search_kb") is True
    assert agent._requires_approval("mcp__fs__read_file") is False

    monkeypatch.setenv("MKAI_AGENT_APPROVAL_TOOLS", "")
    assert agent._requires_approval("mcp__fs__read_file") is False


def test_agent_pauses_for_approval(test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)

    out = agent.run_agent("读一下 a.txt")
    assert out["status"] == "pending_approval"
    assert out["answer"] == ""
    assert out["pending"]["tool"] == "mcp__fs__read_file"
    assert out["pending"]["args"] == {"path": "a.txt"}
    assert calls == []  # 未确认前绝不执行
    assert any(s.get("type") == "approval_required" for s in out["steps"])
    assert out["_checkpoint"]["action"] == "mcp__fs__read_file"


def test_resume_approved_and_rejected(test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)

    paused = agent.run_agent("读一下 a.txt")
    approved = agent.resume_agent_with_approval(paused["_checkpoint"], True)
    assert approved["status"] == "ok"
    assert approved["answer"] == "读完了"
    assert calls == [{"path": "a.txt"}]
    assert any(s.get("type") == "tool" and s.get("approved") for s in approved["steps"])

    paused2 = agent.run_agent("再读一次")
    rejected = agent.resume_agent_with_approval(paused2["_checkpoint"], False)
    assert rejected["status"] == "ok"
    assert rejected["answer"] == "好的，不执行该工具"
    assert len(calls) == 1  # 拒绝后不执行
    assert any(s.get("type") == "tool_rejected" for s in rejected["steps"])


def test_rejection_guard_adds_notice_when_model_omits_it(test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])

    def fake_chat(messages, tools):
        last = messages[-1].get("content") or ""
        if last.startswith("Observation:"):
            if "用户拒绝" in last:
                return {"tool_calls": [], "content": "请手动处理该事项。"}
            return {"tool_calls": [], "content": "已完成"}
        return {"tool_calls": [{"name": "mcp__fs__read_file",
                                "arguments": {"path": "a.txt"}}], "content": ""}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat)
    paused = agent.run_agent("读一下 a.txt")
    rejected = agent.resume_agent_with_approval(paused["_checkpoint"], False)
    assert rejected["status"] == "ok"
    assert rejected["answer"].startswith("已拒绝执行工具 mcp__fs__read_file")
    assert "未执行该操作" in rejected["answer"]
    assert "请手动处理该事项" in rejected["answer"]
    assert calls == []


def test_approval_endpoint_flow(client, test_db, monkeypatch):
    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)

    r = client.post("/agent", json={"question": "读一下 a.txt"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending_approval"
    assert body["approval_id"]
    assert body["pending"]["tool"] == "mcp__fs__read_file"
    assert "_checkpoint" not in body
    assert calls == []

    decision = client.post(f"/agent/approvals/{body['approval_id']}", json={"approved": True})
    assert decision.status_code == 200
    done = decision.json()
    assert done["status"] == "ok"
    assert done["answer"] == "读完了"
    assert done["approved"] is True
    assert done["run_id"]
    assert calls == [{"path": "a.txt"}]

    # 已处理过的确认不能重复提交
    assert client.post(f"/agent/approvals/{body['approval_id']}",
                       json={"approved": True}).status_code == 409
    assert client.post("/agent/approvals/999999", json={"approved": True}).status_code == 404

    # 拒绝路径
    r2 = client.post("/agent", json={"question": "再读一次"})
    aid2 = r2.json()["approval_id"]
    rej = client.post(f"/agent/approvals/{aid2}", json={"approved": False})
    assert rej.json()["answer"] == "好的，不执行该工具"
    assert len(calls) == 1


def test_settings_approval_tools_validation(client, monkeypatch):
    monkeypatch.delenv("MKAI_AGENT_APPROVAL_TOOLS", raising=False)
    r = client.put("/settings", json={"agent_approval_tools": "mcp__*, remember"})
    assert r.status_code == 200
    assert r.json()["agent_approval_tools"] == "mcp__*,remember"

    s = client.get("/settings").json()
    assert s["system"]["agent_approval_tools"] == "mcp__*,remember"

    assert client.put("/settings", json={"agent_approval_tools": "bad pattern!"}).status_code == 400
    many = ",".join(["x"] * 21)
    assert client.put("/settings", json={"agent_approval_tools": many}).status_code == 400


def _fake_chat_with_args(monkeypatch, tool_name, arguments):
    def fake_chat(messages, tools):
        last = messages[-1].get("content") or ""
        if last.startswith("Observation:"):
            if "用户拒绝" in last:
                return {"tool_calls": [], "content": "好的，不执行该工具"}
            return {"tool_calls": [], "content": "已完成"}
        return {"tool_calls": [{"name": tool_name, "arguments": arguments}],
                "content": ""}

    monkeypatch.setattr(agent, "chat_with_tools", fake_chat)


def _preview_tool(calls):
    def _fn(args):
        calls.append(args)
        return "已保存"

    return Tool(name="save_note", desc="保存笔记", schema={"type": "object"},
                fn=_fn, source="mcp:fs", risk="write",
                preview=lambda a: f"新建笔记《{a.get('title')}》")


def test_write_tool_pauses_with_human_preview(test_db, monkeypatch):
    """真实写工具挂起审批时：pending / step / checkpoint 都带人类可读 preview。"""
    from backend import agent_write_tools

    write_tools = agent_write_tools.make_write_tools(lambda: 0)
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "TOOLS", {**agent.TOOLS, **write_tools})
    monkeypatch.setattr(agent, "MCP_TOOLS", {})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["save_note"])
    _fake_chat_with_args(monkeypatch, "save_note",
                         {"title": "RAG 笔记", "content": "正文内容", "tags": ["RAG"]})

    out = agent.run_agent("帮我记一条笔记", role="general")
    expected = "新建笔记《RAG 笔记》，正文 4 字，标签：RAG"
    assert out["status"] == "pending_approval"
    assert out["pending"]["preview"] == expected
    step = next(s for s in out["steps"] if s.get("type") == "approval_required")
    assert step["preview"] == expected
    assert out["_checkpoint"]["preview"] == expected


def test_approval_preview_stored_and_returned(client, test_db, monkeypatch):
    """审批记录落库 preview；查询接口与确认接口都返回 preview。"""
    from backend import agent_approvals

    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"save_note": _preview_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["save_note"])
    _fake_chat_with_args(monkeypatch, "save_note", {"title": "RAG"})

    body = client.post("/agent", json={"question": "保存笔记", "role": "general"}).json()
    assert body["status"] == "pending_approval"
    assert body["pending"]["preview"] == "新建笔记《RAG》"
    aid = body["approval_id"]

    rec = client.get(f"/agent/approvals/{aid}")
    assert rec.status_code == 200
    rec_body = rec.json()
    assert rec_body["preview"] == "新建笔记《RAG》"
    assert rec_body["status"] == "pending"
    assert "state" not in rec_body
    # 跨用户读不到
    assert agent_approvals.get_approval(aid, user_id=99) is None

    done = client.post(f"/agent/approvals/{aid}", json={"approved": True}).json()
    assert done["status"] == "ok"
    assert done["decided_approval"] == {
        "id": aid, "tool": "save_note", "preview": "新建笔记《RAG》", "approved": True,
    }
    assert calls == [{"title": "RAG"}]
    assert client.get(f"/agent/approvals/{aid}").json()["status"] == "approved"
    assert client.get("/agent/approvals/999999").status_code == 404

    # 拒绝路径也保留 preview
    r2 = client.post("/agent", json={"question": "再保存一次", "role": "general"}).json()
    aid2 = r2["approval_id"]
    rej = client.post(f"/agent/approvals/{aid2}", json={"approved": False}).json()
    assert rej["decided_approval"]["preview"] == "新建笔记《RAG》"
    assert rej["decided_approval"]["approved"] is False
    assert len(calls) == 1


def test_write_tools_need_confirm_even_without_patterns(test_db, monkeypatch):
    """写工具凭 Tool.needs_confirm 触发确认，不依赖 agent_approval_tools 配置。"""
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: [])

    assert agent._requires_approval("save_note") is True
    assert agent._requires_approval("update_note_tags") is True
    assert agent._requires_approval("notify_user") is True
    assert agent._requires_approval("search_kb") is False
    assert agent._requires_approval("mcp__fs__read_file") is False

    # 写工具只开放给 general（全部内置）与 knowledge 角色
    assert "save_note" in agent.ROLE_TOOLS["knowledge"]
    token = agent._CURRENT_ROLE.set("knowledge")
    try:
        assert "save_note" in agent._all_tools()
    finally:
        agent._CURRENT_ROLE.reset(token)
    token = agent._CURRENT_ROLE.set("tutor")
    try:
        assert "save_note" not in agent._all_tools()
    finally:
        agent._CURRENT_ROLE.reset(token)


def test_save_note_approve_executes_and_reject_does_not(client, test_db, monkeypatch):
    """端到端：写工具挂起 → 批准后真正入库；拒绝后数据库不变；跨用户审批 404。"""
    from backend import agent_approvals, chunk_service

    chunk_calls = []

    def fake_chunks(document_id, text):
        chunk_calls.append((document_id, text))
        return 2

    monkeypatch.setattr(chunk_service, "save_document_chunks", fake_chunks)
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: [])
    args = {"title": "RAG 笔记", "content": "正文内容", "tags": ["RAG"]}
    _fake_chat_with_args(monkeypatch, "save_note", args)

    def doc_count():
        conn = test_db.get_connection()
        try:
            return conn.execute("SELECT COUNT(*) c FROM documents").fetchone()["c"]
        finally:
            conn.close()

    # 批准路径
    body = client.post("/agent", json={"question": "帮我保存这条笔记",
                                       "role": "knowledge"}).json()
    assert body["status"] == "pending_approval"
    assert body["pending"]["preview"] == "新建笔记《RAG 笔记》，正文 4 字，标签：RAG"
    assert doc_count() == 0
    aid = body["approval_id"]

    done = client.post(f"/agent/approvals/{aid}", json={"approved": True}).json()
    assert done["status"] == "ok"
    assert done["answer"] == "已完成"
    assert done["decided_approval"]["preview"] == "新建笔记《RAG 笔记》，正文 4 字，标签：RAG"
    assert doc_count() == 1
    assert len(chunk_calls) == 1
    conn = test_db.get_connection()
    try:
        row = conn.execute("SELECT title, summary FROM documents").fetchone()
        assert row["title"] == "RAG 笔记"
        assert "RAG" in row["summary"]
    finally:
        conn.close()

    # 拒绝路径
    body2 = client.post("/agent", json={"question": "再保存一条笔记",
                                        "role": "knowledge"}).json()
    aid2 = body2["approval_id"]
    rej = client.post(f"/agent/approvals/{aid2}", json={"approved": False}).json()
    assert rej["status"] == "ok"
    assert rej["answer"] == "好的，不执行该工具"
    assert doc_count() == 1
    assert len(chunk_calls) == 1

    # 跨用户：别人的审批记录查不到也批不了
    other = agent_approvals.create_approval(99, "save_note", args, {})
    assert client.get(f"/agent/approvals/{other}").status_code == 404
    assert client.post(f"/agent/approvals/{other}",
                       json={"approved": True}).status_code == 404
    assert doc_count() == 1


def test_approval_list_api_and_isolation(client, test_db):
    from backend import agent_approvals

    a = agent_approvals.create_approval(0, "save_note", {"title": "A"}, {"secret": 1},
                                        preview="预览A", session_id=12)
    b = agent_approvals.create_approval(0, "notify_user", {"text": "B"}, {},
                                        preview="预览B")
    other = agent_approvals.create_approval(5, "save_note", {}, {}, preview="他人")

    r = client.get("/agent/approvals")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["approvals"]] == [b, a]
    first = body["approvals"][1]
    assert first["preview"] == "预览A"
    assert first["args"] == {"title": "A"}
    assert first["session_id"] == 12
    assert first["status"] == "pending"
    assert "state" not in first
    assert all(item["id"] != other for item in body["approvals"])

    assert agent_approvals.decide_approval(b, "approved") is True
    approved = client.get("/agent/approvals?status=approved").json()
    assert approved["total"] == 1 and approved["approvals"][0]["id"] == b
    pending = client.get("/agent/approvals?status=pending").json()
    assert [item["id"] for item in pending["approvals"]] == [a]

    assert client.get(f"/agent/approvals/{a}").json()["session_id"] == 12
    assert client.get("/agent/approvals?status=unknown").status_code == 400
    assert client.get("/agent/approvals?limit=0").status_code == 400
    assert client.get("/agent/approvals?limit=101").status_code == 400
    assert client.get("/agent/approvals?offset=-1").status_code == 400
    assert client.get("/agent/approvals?limit=1&offset=1").json()["approvals"][0]["id"] == a


def test_cleanup_approvals_expires_pending_and_deletes_old(client, test_db):
    from backend import agent_approvals

    old_pending = agent_approvals.create_approval(0, "save_note", {}, {})
    recent_pending = agent_approvals.create_approval(0, "save_note", {}, {})
    old_approved = agent_approvals.create_approval(0, "save_note", {}, {})
    recent_approved = agent_approvals.create_approval(0, "save_note", {}, {})
    other_old = agent_approvals.create_approval(5, "save_note", {}, {})
    for aid in (old_approved, recent_approved, other_old):
        agent_approvals.decide_approval(aid, "approved")
    conn = test_db.get_connection()
    try:
        for aid in (old_pending, old_approved, other_old):
            conn.execute(
                "UPDATE agent_approvals SET created_at = '2020-01-01 00:00:00' WHERE id = ?",
                (aid,),
            )
        for aid in (old_approved, other_old):
            conn.execute(
                "UPDATE agent_approvals SET decided_at = '2020-01-01T00:00:00' WHERE id = ?",
                (aid,),
            )
        conn.commit()
    finally:
        conn.close()

    r = client.post("/agent/approvals/cleanup", json={"keep_days": 7})
    assert r.status_code == 200
    assert r.json() == {"expired": 1, "deleted": 1}

    assert agent_approvals.get_approval(old_pending, user_id=0)["status"] == "expired"
    assert agent_approvals.get_approval(recent_pending, user_id=0)["status"] == "pending"
    assert agent_approvals.get_approval(old_approved, user_id=0) is None
    assert agent_approvals.get_approval(recent_approved, user_id=0)["status"] == "approved"
    # 其他用户的记录不受当前用户清理影响
    assert agent_approvals.get_approval(other_old, user_id=5)["status"] == "approved"
    # 已过期记录不能再批准
    assert client.post(f"/agent/approvals/{old_pending}",
                       json={"approved": True}).status_code == 409

    assert client.post("/agent/approvals/cleanup", json={"keep_days": 0}).status_code == 400
    assert client.post("/agent/approvals/cleanup", json={"keep_days": 366}).status_code == 400
    assert agent_approvals.cleanup_approvals(keep_days=7, user_id=0) == {
        "expired": 0, "deleted": 0}
    # 全局清理会连同其他用户的超期已处理记录一起删掉
    assert agent_approvals.cleanup_approvals(keep_days=7) == {"expired": 0, "deleted": 1}
    assert agent_approvals.get_approval(other_old, user_id=5) is None


def test_approval_decision_writes_answer_back_to_session(client, test_db, monkeypatch):
    from backend import main as main_module

    calls = []
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {"mcp__fs__read_file": _mcp_tool(calls)})
    monkeypatch.setattr(app_settings, "agent_approval_tools", lambda: ["mcp__*"])
    _fake_chat_sequence(monkeypatch)
    title_calls = []
    monkeypatch.setattr(main_module, "_generate_title",
                        lambda sid, q, a: title_calls.append((sid, q, a)))

    sid = client.post("/sessions", json={"title": "审批会话"}).json()["id"]
    r = client.post("/agent", json={"question": "读一下 a.txt", "session_id": sid})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending_approval"
    aid = body["approval_id"]
    assert client.get(f"/agent/approvals/{aid}").json()["session_id"] == sid

    msgs = client.get(f"/sessions/{sid}/messages").json()["messages"]
    assert [m["role"] for m in msgs] == ["user"]

    done = client.post(f"/agent/approvals/{aid}", json={"approved": True}).json()
    assert done["status"] == "ok" and done["answer"] == "读完了"
    msgs = client.get(f"/sessions/{sid}/messages").json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["content"] == "读完了"
    assert calls == [{"path": "a.txt"}]


def _backdate_approval(test_db, aid, days=10):
    from datetime import datetime, timedelta, timezone
    from backend.database import get_connection

    created = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection()
    try:
        conn.execute("UPDATE agent_approvals SET created_at = ? WHERE id = ?", (created, aid))
        conn.commit()
    finally:
        conn.close()


def test_approval_ttl_days_env(monkeypatch):
    monkeypatch.delenv("MKAI_APPROVAL_TTL_DAYS", raising=False)
    assert agent_approvals.approval_ttl_days() == 7
    monkeypatch.setenv("MKAI_APPROVAL_TTL_DAYS", "3")
    assert agent_approvals.approval_ttl_days() == 3
    for bad in ("0", "-2", "abc", ""):
        monkeypatch.setenv("MKAI_APPROVAL_TTL_DAYS", bad)
        assert agent_approvals.approval_ttl_days() == 7


def test_decide_approval_enforces_ttl_at_decision_time(client, test_db, monkeypatch):
    monkeypatch.setenv("MKAI_APPROVAL_TTL_DAYS", "2")
    old = agent_approvals.create_approval(0, "save_note", {}, {})
    recent = agent_approvals.create_approval(0, "save_note", {}, {})
    _backdate_approval(test_db, old, days=3)

    # 超期 pending：决定时直接标记 expired 并返回 False，不会进入 approved
    assert agent_approvals.decide_approval(old, "approved") is False
    got = agent_approvals.get_approval(old, user_id=0)
    assert got["status"] == "expired"
    assert got["decided_at"]
    assert agent_approvals.decide_approval(old, "approved") is False
    # 未超期照常通过
    assert agent_approvals.decide_approval(recent, "approved") is True
    assert agent_approvals.get_approval(recent, user_id=0)["status"] == "approved"

    # HTTP 兜底：超期审批被拒绝执行，返回 409 且明确说已过期
    old2 = agent_approvals.create_approval(0, "save_note", {}, {})
    _backdate_approval(test_db, old2, days=5)
    r = client.post(f"/agent/approvals/{old2}", json={"approved": True})
    assert r.status_code == 409
    assert "已过期" in r.json()["detail"]
    assert agent_approvals.get_approval(old2, user_id=0)["status"] == "expired"

    # 把 TTL 调大后，同样 5 天前的记录可以正常决定
    monkeypatch.setenv("MKAI_APPROVAL_TTL_DAYS", "30")
    old3 = agent_approvals.create_approval(0, "save_note", {}, {})
    _backdate_approval(test_db, old3, days=5)
    assert agent_approvals.decide_approval(old3, "approved") is True


def test_cleanup_default_uses_env_ttl(client, test_db, monkeypatch):
    monkeypatch.setenv("MKAI_APPROVAL_TTL_DAYS", "3")
    old = agent_approvals.create_approval(0, "save_note", {}, {})
    _backdate_approval(test_db, old, days=5)
    assert agent_approvals.cleanup_approvals(user_id=0) == {"expired": 1, "deleted": 0}
    assert agent_approvals.get_approval(old, user_id=0)["status"] == "expired"

    old2 = agent_approvals.create_approval(0, "save_note", {}, {})
    _backdate_approval(test_db, old2, days=5)
    r = client.post("/agent/approvals/cleanup", json={})
    assert r.status_code == 200
    assert r.json()["expired"] == 1
    assert agent_approvals.get_approval(old2, user_id=0)["status"] == "expired"
