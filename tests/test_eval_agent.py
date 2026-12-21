"""Agent 评估脚本的纯逻辑测试（不联网、不调模型）。"""

import importlib.util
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
    assert len(items) >= 5
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids))
    for it in items:
        assert it["question"] and it["category"]
        assert it.get("expect_keywords")
        if it.get("negative"):
            assert it.get("forbidden_keywords")
