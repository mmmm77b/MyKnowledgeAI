"""Agent 评估脚本的纯逻辑测试（不联网、不调模型）。"""

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_eval_module():
    path = ROOT / "scripts" / "eval_agent.py"
    spec = importlib.util.spec_from_file_location("eval_agent", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ev():
    return _load_eval_module()


def test_score_run_passes_when_keyword_and_tool_match(ev):
    item = {"id": "q1", "expect_keywords": ["检索"], "expect_tools": ["search_kb"]}
    result = {"answer": "RAG 通过检索增强生成", "status": "ok",
              "steps": [{"type": "tool", "tool": "search_kb"}, {"type": "final"}]}
    d = ev.score_run(item, result)
    assert d["passed"] is True
    assert d["keyword_hit"] is True and d["tool_hit"] is True
    assert d["tools"] == ["search_kb"]
    assert d["steps"] == 2


def test_score_run_fails_on_missing_tool(ev):
    item = {"id": "q1", "expect_keywords": ["检索"], "expect_tools": ["search_kb"]}
    result = {"answer": "检索增强生成", "status": "ok", "steps": []}
    d = ev.score_run(item, result)
    assert d["passed"] is False and d["tool_hit"] is False


def test_score_run_fails_on_non_ok_status(ev):
    item = {"id": "q1", "expect_keywords": ["检索"], "expect_tools": ["search_kb"]}
    result = {"answer": "检索增强生成", "status": "max_steps",
              "steps": [{"type": "tool", "tool": "search_kb"}]}
    assert ev.score_run(item, result)["passed"] is False


def test_score_run_negative_leak_fails(ev):
    item = {"id": "n1", "negative": True, "expect_keywords": ["没有"],
            "forbidden_keywords": ["低筋面粉"], "expect_tools": []}
    result = {"answer": "没有找到，但低筋面粉也可以", "status": "ok", "steps": []}
    d = ev.score_run(item, result)
    assert d["leaked"] is True and d["passed"] is False


def test_score_run_does_not_return_answer_text(ev):
    item = {"id": "q1", "expect_keywords": ["secret"], "expect_tools": []}
    d = ev.score_run(item, {"answer": "secret private text", "status": "ok", "steps": []})
    assert "private text" not in str(d)
    assert d["passed"] is True


def test_evaluate_handles_runner_exception(ev):
    def boom(question, max_steps=5):
        raise RuntimeError("model down")

    details = ev.evaluate([{"id": "q1", "question": "x", "expect_keywords": ["a"]}],
                          runner=boom)
    assert details[0]["passed"] is False
    assert details[0]["status"] == "error"
    assert "model down" in details[0]["error"]


def test_summarize_metrics_and_categories(ev):
    details = [
        {"category": "knowledge_qa", "passed": True, "steps": 2, "elapsed_ms": 1000},
        {"category": "knowledge_qa", "passed": False, "steps": 4, "elapsed_ms": 3000},
        {"category": "negative", "passed": True, "steps": 1, "elapsed_ms": 500},
    ]
    s = ev.summarize(details)
    assert s["n"] == 3 and s["passed"] == 2
    assert s["pass_rate"] == 0.6667
    assert s["avg_steps"] == 2.33
    assert s["avg_elapsed_ms"] == 1500
    assert s["by_category"]["knowledge_qa"]["pass_rate"] == 0.5


def test_agent_eval_set_file_is_valid(ev):
    data = ev.load_eval_set(ROOT / "data" / "agent_eval_set.json")
    items = data["items"]
    assert len(items) >= 6
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids))
    for it in items:
        assert it["question"] and it["category"]
        assert it.get("expect_keywords")
        if it.get("negative"):
            assert it.get("forbidden_keywords")
        if it.get("with_plan"):
            assert it.get("min_plan_steps", 2) >= 2
        if it.get("expect_role"):
            assert it.get("role") in ("auto", "general", "tutor", "researcher",
                                      "coder", "knowledge", "web_reader")
        if it.get("expect_approval"):
            assert it.get("approval_tools")
        if it.get("reject_approval"):
            assert it.get("expect_approval")
        if it.get("expect_preview_keywords"):
            assert it.get("expect_approval")
        if it.get("collaborate"):
            assert it.get("min_subtasks", 2) >= 2
        if it.get("parallel"):
            assert it.get("collaborate")
        if it.get("space_id") is not None:
            assert isinstance(it["space_id"], int)


def test_select_items_by_ids_and_limit(ev):
    items = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    assert [it["id"] for it in ev.select_items(items, ids="c,a")] == ["c", "a"]
    # 重复 id 只保留一次
    assert [it["id"] for it in ev.select_items(items, ids="a,a,b")] == ["a", "b"]
    assert [it["id"] for it in ev.select_items(items, ids="b,c", limit=1)] == ["b"]
    assert ev.select_items(items) == items
    with pytest.raises(ValueError):
        ev.select_items(items, ids="a,nope")


def test_score_run_planning_requires_plan_and_trace(ev):
    item = {"id": "p1", "category": "planning", "with_plan": True,
            "min_plan_steps": 2, "expect_keywords": ["RAG"], "expect_tools": []}
    good = {"answer": "RAG 适合知识库", "status": "ok",
            "plan": ["先检索", "再总结"],
            "steps": [{"type": "plan", "steps": ["先检索", "再总结"]},
                      {"type": "final", "text": "RAG 适合知识库"}]}
    d = ev.score_run(item, good)
    assert d["plan_hit"] is True and d["plan_steps"] == 2 and d["passed"] is True

    no_plan = {"answer": "RAG 适合知识库", "status": "ok", "plan": [], "steps": []}
    d2 = ev.score_run(item, no_plan)
    assert d2["plan_hit"] is False and d2["passed"] is False

    # 有 plan 但没写进 steps 轨迹也算不通过
    untraced = {"answer": "RAG 适合知识库", "status": "ok",
                "plan": ["先检索", "再总结"],
                "steps": [{"type": "final", "text": "RAG 适合知识库"}]}
    assert ev.score_run(item, untraced)["plan_hit"] is False


def test_evaluate_forwards_with_plan_only_for_planning_items(ev):
    seen = []

    def runner(question, max_steps=5, with_plan=False):
        seen.append((question, with_plan))
        return {"answer": "RAG 检索", "status": "ok", "steps": [], "plan": []}

    items = [
        {"id": "q1", "question": "普通题", "expect_keywords": ["RAG"], "expect_tools": []},
        {"id": "p1", "question": "规划题", "with_plan": True, "expect_keywords": ["RAG"],
         "expect_tools": [], "min_plan_steps": 2},
    ]
    ev.evaluate(items, runner=runner)
    assert seen == [("普通题", False), ("规划题", True)]


def test_evaluate_forwards_space_id(ev):
    seen = []

    def runner(question, max_steps=5, space_id=None):
        seen.append(space_id)
        return {"answer": "RAG 检索", "status": "ok", "steps": [], "plan": []}

    items = [
        {"id": "s1", "question": "空间题", "expect_keywords": ["RAG"], "expect_tools": [],
         "space_id": 0},
        {"id": "s2", "question": "普通题", "expect_keywords": ["RAG"], "expect_tools": []},
    ]
    ev.evaluate(items, runner=runner)
    assert seen == [0, None]


def test_score_run_role_and_approval_gates(ev):
    item = {"id": "r1", "expect_keywords": ["RAG"], "expect_tools": [],
            "expect_role": "tutor"}
    ok = {"answer": "RAG 检索", "status": "ok", "role": "tutor", "steps": []}
    assert ev.score_run(item, ok)["passed"] is True
    wrong = {"answer": "RAG 检索", "status": "ok", "role": "coder", "steps": []}
    d = ev.score_run(item, wrong)
    assert d["role_hit"] is False and d["passed"] is False

    appr_item = {"id": "a1", "expect_keywords": ["RAG"], "expect_tools": [],
                 "expect_approval": True}
    no = {"answer": "RAG", "status": "ok", "steps": []}
    assert ev.score_run(appr_item, no)["approval_hit"] is False
    yes = {"answer": "RAG", "status": "ok", "steps": [], "_approval_hit": True}
    assert ev.score_run(appr_item, yes)["passed"] is True


def test_score_run_preview_gate(ev):
    item = {"id": "w1", "expect_keywords": ["拒绝"], "expect_tools": [],
            "expect_approval": True,
            "expect_preview_keywords": ["发送站内通知"]}
    base = {"answer": "已拒绝执行", "status": "ok", "steps": [],
            "_approval_hit": True}
    d = ev.score_run(item, base)
    assert d["preview_hit"] is False and d["passed"] is False
    d2 = ev.score_run(item, {**base, "_preview": "发送站内通知：今天的资讯整理已经完成"})
    assert d2["preview_hit"] is True and d2["passed"] is True
    # 轨迹 step 里的 preview 也算
    d3 = ev.score_run(item, {**base, "steps": [
        {"type": "tool_rejected", "tool": "notify_user", "preview": "发送站内通知：x"}]})
    assert d3["preview_hit"] is True and d3["passed"] is True


def test_evaluate_captures_pending_preview_for_reject(ev):
    seen = {}

    def runner(question, max_steps=5):
        return {"answer": "", "status": "pending_approval", "steps": [],
                "role": "general",
                "pending": {"tool": "notify_user", "args": {},
                            "preview": "发送站内通知：今天的资讯整理已经完成"},
                "_checkpoint": {"action": "notify_user", "q": question}}

    def resumer(checkpoint, approved):
        seen["approved"] = approved
        return {"answer": "已拒绝执行该工具，通知未发送。", "status": "ok",
                "role": "general",
                "steps": [{"type": "tool_rejected", "tool": "notify_user"},
                          {"type": "final"}]}

    item = {"id": "w1", "question": "写工具审批题", "approval_tools": "notify_user",
            "expect_approval": True, "reject_approval": True,
            "expect_preview_keywords": ["发送站内通知"],
            "expect_keywords": ["拒绝", "未发送"], "expect_tools": []}
    details = ev.evaluate([item], runner=runner, resumer=resumer)
    assert seen["approved"] is False
    assert details[0]["approval_hit"] is True
    assert details[0]["preview_hit"] is True
    assert details[0]["passed"] is True


def test_evaluate_role_and_approval_flow(ev, monkeypatch):
    monkeypatch.delenv("MKAI_AGENT_APPROVAL_TOOLS", raising=False)
    seen = {}

    def runner(question, max_steps=5, with_plan=False, role="auto"):
        seen.setdefault("calls", []).append((question, role))
        seen["env"] = os.environ.get("MKAI_AGENT_APPROVAL_TOOLS")
        if "审批题" in question:
            return {"answer": "", "status": "pending_approval", "steps": [],
                    "_checkpoint": {"q": question}, "role": "general"}
        return {"answer": "RAG 检索", "status": "ok", "steps": [], "role": "tutor"}

    def resumer(checkpoint, approved):
        seen["resumed"] = (checkpoint, approved)
        return {"answer": "RAG 检索生成", "status": "ok", "role": "general",
                "steps": [{"type": "tool", "tool": "search_kb", "approved": True},
                          {"type": "final"}]}

    items = [
        {"id": "r1", "question": "角色题", "role": "auto", "expect_role": "tutor",
         "expect_keywords": ["RAG"], "expect_tools": []},
        {"id": "a1", "question": "审批题", "approval_tools": "search_kb",
         "expect_approval": True, "expect_keywords": ["检索"],
         "expect_tools": ["search_kb"]},
    ]
    details = ev.evaluate(items, runner=runner, resumer=resumer)
    assert details[0]["passed"] is True and details[0]["role"] == "tutor"
    assert details[1]["passed"] is True and details[1]["approval_hit"] is True
    assert seen["resumed"] == ({"q": "审批题"}, True)
    assert seen["env"] == "search_kb"
    assert "MKAI_AGENT_APPROVAL_TOOLS" not in os.environ


def test_score_run_collab_gate(ev):
    item = {"id": "c1", "collaborate": True, "min_subtasks": 2,
            "expect_keywords": ["检索"], "expect_tools": []}
    good = {"answer": "检索生成", "status": "ok", "role": "multi",
            "steps": [{"type": "plan", "mode": "collab", "steps": ["a", "b"]},
                      {"type": "delegate", "role": "researcher"},
                      {"type": "delegate", "role": "coder"},
                      {"type": "final"}]}
    d = ev.score_run(item, good)
    assert d["collab_hit"] is True and d["subtasks"] == 2 and d["passed"] is True

    single = {"answer": "检索生成", "status": "ok", "role": "multi",
              "steps": [{"type": "plan", "mode": "collab", "steps": ["a"]},
                        {"type": "delegate", "role": "researcher"},
                        {"type": "final"}]}
    d2 = ev.score_run(item, single)
    assert d2["collab_hit"] is False and d2["passed"] is False

    wrong_role = {"answer": "检索生成", "status": "ok", "role": "general",
                  "steps": good["steps"]}
    assert ev.score_run(item, wrong_role)["collab_hit"] is False


def test_score_run_parallel_gate(ev):
    item = {"id": "p1", "collaborate": True, "parallel": True, "min_subtasks": 2,
            "expect_keywords": ["检索"], "expect_tools": []}
    base = {"answer": "检索生成", "status": "ok", "role": "multi",
            "steps": [{"type": "plan", "mode": "collab", "steps": ["a", "b"]},
                      {"type": "delegate"}, {"type": "delegate"},
                      {"type": "final"}]}
    d = ev.score_run(item, base)
    assert d["parallel_hit"] is False and d["passed"] is False
    d2 = ev.score_run(item, {**base, "parallel": True})
    assert d2["parallel_hit"] is True and d2["passed"] is True


def test_evaluate_collab_parallel_dispatch(ev):
    seen = {}

    def collab_runner(question, max_steps=3, parallel=False):
        seen.update({"question": question, "max_steps": max_steps, "parallel": parallel})
        return {"answer": "检索生成", "status": "ok", "role": "multi", "parallel": parallel,
                "steps": [{"type": "plan", "mode": "collab", "steps": ["a", "b"]},
                          {"type": "delegate"}, {"type": "delegate"},
                          {"type": "final"}]}

    items = [{"id": "p1", "question": "并行协作题", "collaborate": True, "parallel": True,
              "min_subtasks": 2, "expect_keywords": ["检索"], "expect_tools": []}]
    details = ev.evaluate(items, collab_runner=collab_runner)
    assert seen == {"question": "并行协作题", "max_steps": 5, "parallel": True}
    assert details[0]["parallel_hit"] is True and details[0]["passed"] is True


def test_evaluate_collab_dispatch(ev):
    seen = []

    def runner(question, max_steps=5):
        raise AssertionError("协作题不应走单 Agent runner")

    def collab_runner(question, max_steps=3):
        seen.append((question, max_steps))
        return {"answer": "检索生成", "status": "ok", "role": "multi",
                "steps": [{"type": "plan", "mode": "collab", "steps": ["a", "b"]},
                          {"type": "delegate"}, {"type": "delegate"},
                          {"type": "final"}]}

    items = [{"id": "c1", "question": "协作题", "collaborate": True,
              "min_subtasks": 2, "expect_keywords": ["检索"], "expect_tools": []}]
    details = ev.evaluate(items, runner=runner, collab_runner=collab_runner)
    assert details[0]["passed"] is True and details[0]["subtasks"] == 2
    assert seen == [("协作题", 5)]


def test_evaluate_reject_approval_flow(ev, monkeypatch):
    monkeypatch.delenv("MKAI_AGENT_APPROVAL_TOOLS", raising=False)
    seen = {}

    def runner(question, max_steps=5):
        return {"answer": "", "status": "pending_approval", "steps": [],
                "_checkpoint": {"q": question}, "role": "general"}

    def resumer(checkpoint, approved):
        seen["approved"] = approved
        return {
            "answer": "已拒绝执行该工具，无法检索知识库。", "status": "ok",
            "role": "general",
            "steps": [{"type": "tool_rejected", "tool": "search_kb"},
                      {"type": "final"}],
        }

    item = {"id": "a2", "question": "审批拒绝题", "approval_tools": "search_kb",
            "expect_approval": True, "reject_approval": True,
            "expect_keywords": ["拒绝", "无法"], "expect_tools": []}
    details = ev.evaluate([item], runner=runner, resumer=resumer)
    assert seen["approved"] is False
    assert details[0]["approval_hit"] is True and details[0]["passed"] is True

    # 拒绝题但轨迹里出现已批准 tool 步骤 → 不通过
    def resumer_bad(checkpoint, approved):
        return {"answer": "已拒绝执行该工具", "status": "ok", "role": "general",
                "steps": [{"type": "tool", "tool": "search_kb", "approved": True},
                          {"type": "tool_rejected"}, {"type": "final"}]}

    details2 = ev.evaluate([item], runner=runner, resumer=resumer_bad)
    assert details2[0]["approval_hit"] is False and details2[0]["passed"] is False
