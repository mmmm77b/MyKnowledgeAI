"""多 Agent 协作（任务拆解 / 子 Agent 执行 / 汇总 / 审批恢复）的测试。"""

import json

import pytest
from fastapi.testclient import TestClient

from backend import agent, agent_runs, collab
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def no_mcp(monkeypatch):
    monkeypatch.setattr(agent, "_mcp_loaded", True)
    monkeypatch.setattr(agent, "MCP_TOOLS", {})


def _tasks_json(tasks):
    return json.dumps({"tasks": tasks}, ensure_ascii=False)


def test_parse_tasks_validates_roles_and_limits(no_mcp):
    raw = _tasks_json([
        {"role": "researcher", "task": "研究 RAG 流程"},
        {"role": "auto", "task": "这段 Python 代码为什么报错"},
        {"role": "unknown", "task": "请讲解一下向量检索"},
        {"task": "整理标题和标签"},
        {"role": "coder", "task": "第五个任务应被截断"},
    ])
    tasks = collab.parse_tasks(raw, "总问题")
    assert len(tasks) == collab.MAX_SUBTASKS
    assert tasks[0] == {"role": "researcher", "task": "研究 RAG 流程"}
    assert tasks[1]["role"] == "coder"
    assert tasks[2]["role"] == "tutor"
    assert tasks[3]["role"] == "knowledge"
    assert collab.parse_tasks("not json", "x") == []


def test_decompose_falls_back_to_single_task(no_mcp, monkeypatch):
    def boom(prompt, think=False):
        raise RuntimeError("model down")

    monkeypatch.setattr(collab, "chat_with_llm", boom)
    tasks = collab.decompose("请讲解一下 RAG 的原理")
    assert tasks == [{"role": "tutor", "task": "请讲解一下 RAG 的原理"}]

    monkeypatch.setattr(collab, "chat_with_llm", lambda prompt, think=False: "纯文本")
    tasks2 = collab.decompose("这段 Python 代码报错了")
    assert tasks2 == [{"role": "coder", "task": "这段 Python 代码报错了"}]


def test_run_collab_delegates_and_synthesizes(no_mcp, monkeypatch):
    calls = []
    seen_prompts = []

    def fake_llm(prompt, think=False):
        seen_prompts.append(prompt)
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "研究 RAG 核心流程"},
                {"role": "coder", "task": "给出一个 RAG 代码示例"},
            ])
        return "综合答案：RAG 先检索再生成，可减少编造。"

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        calls.append((question, role))
        return {
            "answer": f"{role} 的结果：{question}",
            "steps": [{"type": "tool", "tool": "search_kb"},
                      {"type": "final", "text": "ok"}],
            "status": "ok", "role": role,
        }

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    out = collab.run_collab("请研究 RAG 并给代码示例", user_id=7, max_steps=3)
    assert calls == [("研究 RAG 核心流程", "researcher"),
                     ("给出一个 RAG 代码示例", "coder")]
    assert out["status"] == "ok"
    assert out["role"] == "multi"
    assert out["role_label"] == "多 Agent 协作"
    assert out["answer"] == "综合答案：RAG 先检索再生成，可减少编造。"
    assert out["plan"] == ["技术研究：研究 RAG 核心流程", "编程开发：给出一个 RAG 代码示例"]
    assert out["steps"][0]["type"] == "plan"
    assert out["steps"][0]["mode"] == "collab"
    delegates = [s for s in out["steps"] if s.get("type") == "delegate"]
    assert [d["role"] for d in delegates] == ["researcher", "coder"]
    assert delegates[0]["tools"] == ["search_kb"]
    assert delegates[0]["task"] == "研究 RAG 核心流程"
    assert out["steps"][-1]["type"] == "final"
    assert len(out["results"]) == 2
    assert "综合" in seen_prompts[-1] or "汇总者" in seen_prompts[-1]


def test_synthesize_fallback_when_llm_fails(no_mcp, monkeypatch):
    def fake_llm(prompt, think=False):
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "tutor", "task": "解释概念"},
                {"role": "knowledge", "task": "整理标签"},
            ])
        raise RuntimeError("summary down")

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        return {"answer": f"完成了：{question}", "steps": [], "status": "ok", "role": role}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    out = collab.run_collab("解释概念并整理标签")
    assert out["status"] == "ok"
    assert "完成了：解释概念" in out["answer"]
    assert "完成了：整理标签" in out["answer"]
    assert out["steps"][-1]["type"] == "final"


def test_collab_pending_approval_and_resume(no_mcp, monkeypatch):
    def fake_llm(prompt, think=False):
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "检索资料"},
                {"role": "coder", "task": "写示例"},
            ])
        return "汇总：检索资料 + 写示例"

    calls = []

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        calls.append((question, role))
        if question == "检索资料":
            return {
                "answer": "", "status": "pending_approval",
                "steps": [{"type": "approval_required", "tool": "search_kb",
                           "input": "RAG"}],
                "pending": {"tool": "search_kb", "args": {"query": "RAG"}},
                "role": role,
                "_checkpoint": {"question": question, "role": role, "action": "search_kb"},
            }
        return {"answer": "示例代码", "steps": [{"type": "tool", "tool": "summarize"}],
                "status": "ok", "role": role}

    resume_seen = {}

    def fake_resume(checkpoint, approved, user_id=None):
        resume_seen["checkpoint"] = checkpoint
        resume_seen["approved"] = approved
        return {
            "answer": "检索到 RAG 流程", "status": "ok",
            "steps": [{"type": "tool", "tool": "search_kb", "approved": True},
                      {"type": "final", "text": "检索到 RAG 流程"}],
            "role": checkpoint.get("role"),
        }

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)
    monkeypatch.setattr(agent, "resume_agent_with_approval", fake_resume)

    paused = collab.run_collab("检索资料并写示例", user_id=3)
    assert paused["status"] == "pending_approval"
    assert paused["role"] == "multi"
    assert paused["pending"]["tool"] == "search_kb"
    assert calls == [("检索资料", "researcher")]
    cp = paused["_checkpoint"]
    assert cp["mode"] == "collab"
    assert cp["index"] == 0
    assert cp["results"] == []
    assert any(s.get("type") == "approval_required" and s.get("role") == "researcher"
               for s in paused["steps"])

    done = collab.resume_collab_with_approval(cp, True, user_id=3)
    assert resume_seen["approved"] is True
    assert resume_seen["checkpoint"]["action"] == "search_kb"
    assert calls[-1] == ("写示例", "coder")
    assert done["status"] == "ok"
    assert done["answer"] == "汇总：检索资料 + 写示例"
    delegates = [s for s in done["steps"] if s.get("type") == "delegate"]
    assert len(delegates) == 2
    assert delegates[0]["approved"] is True
    assert delegates[0]["tools"] == ["search_kb"]
    assert delegates[1]["role"] == "coder"


def test_collab_chained_pending_approval(no_mcp, monkeypatch):
    monkeypatch.setattr(collab, "chat_with_llm",
                        lambda prompt, think=False: _tasks_json([
                            {"role": "coder", "task": "任务A"},
                        ]))

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        return {"answer": "", "status": "pending_approval", "steps": [],
                "pending": {"tool": "search_kb", "args": {"query": "q1"}},
                "_checkpoint": {"question": question, "action": "search_kb", "role": role}}

    def fake_resume(checkpoint, approved, user_id=None):
        return {"answer": "", "status": "pending_approval", "steps": [],
                "pending": {"tool": "remember", "args": {"content": "x"}},
                "_checkpoint": {"question": "任务A", "action": "remember", "role": "coder"}}

    monkeypatch.setattr(agent, "run_agent", fake_run_agent)
    monkeypatch.setattr(agent, "resume_agent_with_approval", fake_resume)

    paused = collab.run_collab("任务A")
    paused2 = collab.resume_collab_with_approval(paused["_checkpoint"], True)
    assert paused2["status"] == "pending_approval"
    assert paused2["pending"]["tool"] == "remember"
    assert paused2["_checkpoint"]["sub_checkpoint"]["action"] == "remember"
    assert paused2["_checkpoint"]["index"] == 0


def test_collab_api_records_multi_role(client, monkeypatch):
    seen = {}

    def fake_collab(question, user_id=None, max_steps=3, history=None):
        seen["question"] = question
        seen["history"] = history
        return {
            "answer": "协作答案", "steps": [{"type": "final", "text": "协作答案"}],
            "status": "ok", "error": "", "role": "multi", "role_label": "多 Agent 协作",
            "plan": ["技术研究：研究", "编程开发：示例"], "tasks": [], "results": [],
        }

    monkeypatch.setattr(collab, "run_collab", fake_collab)

    r = client.post("/agent", json={"question": "研究并示例", "collaborate": True})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "multi"
    assert body["role_label"] == "多 Agent 协作"
    assert body["answer"] == "协作答案"
    assert seen["question"] == "研究并示例"
    saved = client.get(f"/agent/runs/{body['run_id']}").json()
    assert saved["agent_role"] == "multi"

    # 继续执行也支持协作模式
    rid = agent_runs.record_run(0, "旧任务", "旧答案", [], status="max_steps")
    seen_continue = {}

    def fake_collab2(question, user_id=None, max_steps=3, history=None):
        seen_continue["history"] = history
        return {"answer": "继续协作答案", "steps": [], "status": "ok", "error": "",
                "role": "multi", "role_label": "多 Agent 协作"}

    monkeypatch.setattr(collab, "run_collab", fake_collab2)
    r2 = client.post(f"/agent/runs/{rid}/continue", json={"collaborate": True})
    assert r2.status_code == 200
    assert r2.json()["role"] == "multi"
    assert seen_continue["history"]


def test_collab_approval_endpoint_dispatches(client, monkeypatch):
    def fake_collab(question, user_id=None, max_steps=3, history=None):
        return {
            "answer": "", "steps": [{"type": "approval_required", "tool": "search_kb",
                                     "role": "researcher"}],
            "status": "pending_approval", "error": "", "role": "multi",
            "role_label": "多 Agent 协作",
            "pending": {"tool": "search_kb", "args": {"query": "RAG"}},
            "_checkpoint": {"mode": "collab", "question": question, "role": "multi",
                            "max_steps": 3, "tasks": [], "index": 0,
                            "results": [], "steps": []},
        }

    monkeypatch.setattr(collab, "run_collab", fake_collab)
    r = client.post("/agent", json={"question": "研究 RAG", "collaborate": True})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending_approval"
    assert body["approval_id"]
    assert "_checkpoint" not in body

    seen = {}

    def fake_resume(checkpoint, approved, user_id=None):
        seen["mode"] = checkpoint.get("mode")
        seen["approved"] = approved
        return {"answer": "协作完成", "steps": [{"type": "final", "text": "协作完成"}],
                "status": "ok", "error": "", "role": "multi",
                "role_label": "多 Agent 协作"}

    monkeypatch.setattr(collab, "resume_collab_with_approval", fake_resume)
    decision = client.post(f"/agent/approvals/{body['approval_id']}",
                           json={"approved": True})
    assert decision.status_code == 200
    done = decision.json()
    assert done["answer"] == "协作完成"
    assert seen == {"mode": "collab", "approved": True}
    saved = client.get(f"/agent/runs/{done['run_id']}").json()
    assert saved["agent_role"] == "multi"
