"""多 Agent 协作（任务拆解 / 子 Agent 执行 / 汇总 / 审批恢复 / 并行与超时）的测试。"""

import json
import threading
import time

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


def test_subtask_history_shares_conversation_and_total_task(no_mcp, monkeypatch):
    def fake_llm(prompt, think=False):
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "任务一"},
                {"role": "coder", "task": "任务二"},
            ])
        return "汇总答案"

    histories = {}

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        histories[question] = history
        return {"answer": "ok", "steps": [], "status": "ok", "role": role}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)
    conv = [{"role": "user", "content": "之前讨论过 RAG"},
            {"role": "assistant", "content": "是的"}]

    collab.run_collab("继续研究 RAG", history=conv)
    for task in ("任务一", "任务二"):
        h = histories[task]
        assert h[0] == {"role": "user", "content": "之前讨论过 RAG"}
        assert h[1] == {"role": "assistant", "content": "是的"}
        assert any("多 Agent 协作总任务：继续研究 RAG" in m["content"] for m in h)
        assert h[-1]["role"] == "assistant"

    # 无历史时也注入总任务上下文；并行模式同样共享
    histories.clear()
    collab.run_collab("并行研究 RAG", parallel=True, timeout=5)
    for task in ("任务一", "任务二"):
        h = histories[task]
        assert len(h) == 2
        assert "多 Agent 协作总任务：并行研究 RAG" in h[0]["content"]


def test_synthesize_prompt_asks_to_handle_conflicts(no_mcp, monkeypatch):
    prompts = []

    def fake_llm(prompt, think=False):
        prompts.append(prompt)
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "观点A"},
                {"role": "coder", "task": "观点B"},
            ])
        return "存在冲突：A 认为快，B 认为慢，需进一步验证。"

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        return {"answer": f"{question} 的结果", "steps": [], "status": "ok",
                "role": role}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    out = collab.run_collab("对比两种观点")
    synth_prompt = prompts[-1]
    assert "冲突" in synth_prompt and "不要强行合并" in synth_prompt
    assert "冲突" in out["answer"]


def test_resolve_timeout_param_env_and_invalid(monkeypatch):
    monkeypatch.delenv("MKAI_COLLAB_TIMEOUT", raising=False)
    assert collab.resolve_timeout() == collab.DEFAULT_SUBTASK_TIMEOUT
    assert collab.resolve_timeout(12) == 12
    assert collab.resolve_timeout(0) is None
    assert collab.resolve_timeout(-5) is None
    monkeypatch.setenv("MKAI_COLLAB_TIMEOUT", "45")
    assert collab.resolve_timeout() == 45
    monkeypatch.setenv("MKAI_COLLAB_TIMEOUT", "0")
    assert collab.resolve_timeout() is None
    monkeypatch.setenv("MKAI_COLLAB_TIMEOUT", "not-a-number")
    assert collab.resolve_timeout() == collab.DEFAULT_SUBTASK_TIMEOUT


def test_parallel_runs_concurrently_and_keeps_task_order(no_mcp, monkeypatch):
    barrier = threading.Barrier(2, timeout=2)

    def fake_llm(prompt, think=False):
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "任务一"},
                {"role": "coder", "task": "任务二"},
            ])
        return "并行汇总答案"

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        # 两个子任务必须同时在跑才能过栅栏；串行执行会超时抛 BrokenBarrierError
        barrier.wait()
        return {"answer": f"完成：{question}", "steps": [],
                "status": "ok", "role": role}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    out = collab.run_collab("并行任务", max_steps=3, parallel=True, timeout=5)
    assert out["status"] == "ok"
    assert out["parallel"] is True
    assert out["answer"] == "并行汇总答案"
    plan = out["steps"][0]
    assert plan["parallel"] is True
    assert plan["timeout_seconds"] == 5
    delegates = [s for s in out["steps"] if s.get("type") == "delegate"]
    assert [d["task"] for d in delegates] == ["任务一", "任务二"]
    assert [r["task"] for r in out["results"]] == ["任务一", "任务二"]
    assert [r["status"] for r in out["results"]] == ["ok", "ok"]


def test_parallel_timeout_marks_task_and_continues(no_mcp, monkeypatch):
    prompts = []

    def fake_llm(prompt, think=False):
        prompts.append(prompt)
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "慢任务"},
                {"role": "coder", "task": "快任务"},
            ])
        return "已汇总（慢任务超时）"

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        if question == "慢任务":
            time.sleep(0.8)
        return {"answer": f"完成：{question}", "steps": [],
                "status": "ok", "role": role}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    started = time.perf_counter()
    out = collab.run_collab("并行超时", parallel=True, timeout=0.15)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.7  # 不等待慢任务
    assert out["status"] == "ok"
    assert out["answer"] == "已汇总（慢任务超时）"
    delegates = [s for s in out["steps"] if s.get("type") == "delegate"]
    assert delegates[0]["status"] == "timeout"
    assert "超时" in delegates[0]["answer"]
    assert "timeout" in delegates[0]["error"]
    assert delegates[1]["status"] == "ok"
    assert [r["status"] for r in out["results"]] == ["timeout", "ok"]
    assert "状态：timeout" in prompts[-1]


def test_parallel_exception_isolated_to_one_task(no_mcp, monkeypatch):
    def fake_llm(prompt, think=False):
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "会失败"},
                {"role": "coder", "task": "正常"},
            ])
        raise RuntimeError("summary down")

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        if question == "会失败":
            raise RuntimeError("model down")
        return {"answer": "正常结果", "steps": [], "status": "ok", "role": role}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)

    out = collab.run_collab("并行异常", parallel=True, timeout=5)
    assert out["status"] == "ok"
    assert out["parallel"] is True
    assert [r["status"] for r in out["results"]] == ["error", "ok"]
    assert "子任务执行失败" in out["results"][0]["answer"]
    delegates = [s for s in out["steps"] if s.get("type") == "delegate"]
    assert delegates[0]["status"] == "error" and delegates[0]["error"]
    assert "正常结果" in out["answer"]


def test_parallel_multiple_pending_approvals_resume_in_order(no_mcp, monkeypatch):
    def fake_llm(prompt, think=False):
        if "任务调度器" in prompt:
            return _tasks_json([
                {"role": "researcher", "task": "任务A"},
                {"role": "coder", "task": "任务B"},
            ])
        return "并行协作完成"

    calls = []

    def fake_run_agent(question, max_steps=5, history=None, user_id=None,
                       with_plan=False, role="auto"):
        calls.append(question)
        return {
            "answer": "", "status": "pending_approval",
            "steps": [{"type": "approval_required", "tool": "search_kb",
                       "input": question}],
            "pending": {"tool": "search_kb", "args": {"query": question}},
            "role": role,
            "_checkpoint": {"question": question, "role": role, "action": "search_kb"},
        }

    def fake_resume(checkpoint, approved, user_id=None):
        q = checkpoint["question"]
        return {"answer": f"完成 {q}", "status": "ok",
                "steps": [{"type": "tool", "tool": "search_kb", "approved": True}],
                "role": checkpoint.get("role")}

    monkeypatch.setattr(collab, "chat_with_llm", fake_llm)
    monkeypatch.setattr(agent, "run_agent", fake_run_agent)
    monkeypatch.setattr(agent, "resume_agent_with_approval", fake_resume)

    paused = collab.run_collab("两个都要确认", parallel=True, timeout=5)
    assert paused["status"] == "pending_approval"
    assert paused["parallel"] is True
    assert paused["pending"]["args"] == {"query": "任务A"}
    assert sorted(calls) == ["任务A", "任务B"]
    cp = paused["_checkpoint"]
    assert cp["parallel"] is True
    assert cp["active_index"] == 0
    assert [item["index"] for item in cp["pending_list"]] == [0, 1]
    assert cp["slots"] == [None, None]
    steps = [s for s in paused["steps"] if s.get("type") == "approval_required"]
    assert len(steps) == 1 and steps[0]["task"] == "任务A"

    paused2 = collab.resume_collab_with_approval(cp, True, user_id=3)
    assert paused2["status"] == "pending_approval"
    assert paused2["pending"]["args"] == {"query": "任务B"}
    cp2 = paused2["_checkpoint"]
    assert cp2["active_index"] == 1
    assert [item["index"] for item in cp2["pending_list"]] == [1]
    assert len(calls) == 2  # 不重跑已完成的子任务
    steps2 = [s for s in paused2["steps"] if s.get("type") == "approval_required"]
    assert [s["task"] for s in steps2] == ["任务A", "任务B"]

    done = collab.resume_collab_with_approval(cp2, False, user_id=3)
    assert done["status"] == "ok"
    assert done["answer"] == "并行协作完成"
    assert len(calls) == 2
    assert [r["task"] for r in done["results"]] == ["任务A", "任务B"]
    delegates = [s for s in done["steps"] if s.get("type") == "delegate"]
    assert [d["approved"] for d in delegates] == [True, False]
    assert all(d["status"] == "ok" for d in delegates)


def test_parallel_reapproval_chain(no_mcp, monkeypatch):
    monkeypatch.setattr(collab, "chat_with_llm", lambda prompt, think=False: (
        _tasks_json([{"role": "knowledge", "task": "保存笔记"}])
        if "任务调度器" in prompt else "完成"))
    monkeypatch.setattr(agent, "run_agent", lambda question, max_steps=5, history=None,
                        user_id=None, with_plan=False, role="auto": {
        "answer": "", "status": "pending_approval", "steps": [],
        "pending": {"tool": "save_note", "args": {"title": "x"}},
        "role": role,
        "_checkpoint": {"question": question, "action": "save_note", "role": role},
    })

    resumed_tools = []

    def fake_resume(checkpoint, approved, user_id=None):
        resumed_tools.append(checkpoint.get("action"))
        if checkpoint.get("action") == "save_note":
            return {"answer": "", "status": "pending_approval", "steps": [],
                    "pending": {"tool": "notify_user", "args": {"text": "x"}},
                    "role": checkpoint.get("role"),
                    "_checkpoint": {"question": checkpoint.get("question"),
                                    "action": "notify_user", "role": checkpoint.get("role")}}
        return {"answer": "已保存", "status": "ok", "steps": [],
                "role": checkpoint.get("role")}

    monkeypatch.setattr(agent, "resume_agent_with_approval", fake_resume)

    paused = collab.run_collab("保存笔记", parallel=True)
    assert paused["status"] == "pending_approval"
    assert paused["pending"]["tool"] == "save_note"
    paused2 = collab.resume_collab_with_approval(paused["_checkpoint"], True)
    assert paused2["status"] == "pending_approval"
    assert paused2["pending"]["tool"] == "notify_user"
    assert paused2["_checkpoint"]["active_index"] == 0
    done = collab.resume_collab_with_approval(paused2["_checkpoint"], True)
    assert done["status"] == "ok"
    assert done["answer"] == "完成"
    assert resumed_tools == ["save_note", "notify_user"]
    approvals = [s["tool"] for s in done["steps"] if s.get("type") == "approval_required"]
    assert approvals == ["save_note", "notify_user"]
    delegates = [s for s in done["steps"] if s.get("type") == "delegate"]
    assert len(delegates) == 1 and delegates[0]["approved"] is True


def test_collab_api_parallel_and_timeout_flags(client, monkeypatch):
    seen = {}

    def fake_collab(question, user_id=None, max_steps=3, history=None,
                    parallel=False, timeout=None):
        seen.update({"question": question, "parallel": parallel, "timeout": timeout})
        return {"answer": "并行答案", "steps": [{"type": "final", "text": "并行答案"}],
                "status": "ok", "error": "", "role": "multi",
                "role_label": "多 Agent 协作", "parallel": True}

    monkeypatch.setattr(collab, "run_collab", fake_collab)
    r = client.post("/agent", json={
        "question": "并行研究", "collaborate": True,
        "collab_parallel": True, "collab_timeout": 30,
    })
    assert r.status_code == 200
    assert r.json()["parallel"] is True
    assert seen == {"question": "并行研究", "parallel": True, "timeout": 30}

    assert client.post("/agent", json={
        "question": "x", "collaborate": True, "collab_timeout": 0,
    }).status_code == 400
    assert client.post("/agent", json={
        "question": "x", "collaborate": True, "collab_timeout": 601,
    }).status_code == 400

    rid = agent_runs.record_run(0, "旧任务", "旧答案", [], status="max_steps")
    r2 = client.post(f"/agent/runs/{rid}/continue", json={
        "collaborate": True, "collab_parallel": True, "collab_timeout": 45,
    })
    assert r2.status_code == 200
    assert seen["parallel"] is True and seen["timeout"] == 45
    assert client.post(f"/agent/runs/{rid}/continue", json={
        "collaborate": True, "collab_timeout": 999,
    }).status_code == 400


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


def test_detect_conflicts_flags_duplicate_task_and_answer():
    from backend import collab
    rs = [
        {"role": "researcher", "task": "研究 RAG 的核心流程",
         "answer": "相同的答案文本内容足够长足够长"},
        {"role": "tutor", "task": "研究 RAG 的核心流程",
         "answer": "相同的答案文本内容足够长足够长"},
    ]
    sigs = collab.detect_conflicts(rs)
    types = {s["type"] for s in sigs}
    assert "duplicate_task" in types
    assert "duplicate_answer" in types


def test_detect_conflicts_flags_contradiction():
    from backend import collab
    rs = [
        {"task": "A 方案可行吗", "answer": "这个方案可以，我建议采用。"},
        {"task": "B 方案检查", "answer": "这个方案不可以，存在风险。"},
    ]
    sigs = collab.detect_conflicts(rs)
    assert any(s["type"] == "contradiction" for s in sigs)
    assert "可以" in sigs[0]["detail"]


def test_finish_records_conflict_signal_step(monkeypatch):
    from backend import collab
    monkeypatch.setattr(collab, "chat_with_llm", lambda prompt, think=False: "汇总答案")
    results = [
        {"role": "researcher", "task": "方案是否可行", "answer": "可以，方案没问题。"},
        {"role": "coder", "task": "方案安全评估", "answer": "不可以，存在漏洞。"},
    ]
    out = collab._finish("问题", [], results, [], None)
    assert out["conflicts"]
    assert any(st.get("type") == "conflict_signal" for st in out["steps"])

    ok_results = [
        {"role": "a", "task": "x", "answer": "正常结论一"},
        {"role": "b", "task": "y", "answer": "正常结论二"},
    ]
    out2 = collab._finish("问题", [], ok_results, [], None)
    assert out2["conflicts"] == []
    assert not any(st.get("type") == "conflict_signal" for st in out2["steps"])
