"""学习讲解（POST /learn）的测试：不联网、不调真模型。"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import learning, notifications
from backend.main import app


@pytest.fixture
def client(test_db):
    with TestClient(app) as c:
        yield c


RESULTS = [
    {"chunk_id": 1, "document_id": 17, "title": "检索增强生成 RAG 入门",
     "content": "RAG 是检索增强生成，先检索资料再生成答案。", "score": 0.9},
]


def test_reminders_rules_and_user_isolation(test_db):
    for _ in range(3):
        learning.record_attempt(0, "薄弱主题", "intermediate", "q", 0, 1, False)
    learning.record_attempt(0, "新主题", "beginner", "q", 0, 0, True)
    for _ in range(3):
        learning.record_attempt(0, "已掌握", "advanced", "q", 0, 0, True)
    for _ in range(3):
        learning.record_attempt(0, "久未复习", "beginner", "q", 0, 0, True)
    plan_id = learning.save_plan(0, "RAG", "beginner", "RAG 学习计划", "目标", [
        {"title": "第一步", "task": "t1"},
        {"title": "第二步", "task": "t2"},
        {"title": "第三步", "task": "t3"},
    ])
    learning.set_plan_progress(plan_id, [0], user_id=0)
    done_id = learning.save_plan(0, "完成主题", "beginner", "完成计划", "",
                                 [{"title": "唯一", "task": "t"}])
    learning.set_plan_progress(done_id, [0], user_id=0)
    for _ in range(3):
        learning.record_attempt(9, "别人薄弱", "beginner", "q", 0, 1, False)

    conn = test_db.get_connection()
    try:
        old = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=10)).strftime(
            "%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE learning_attempts SET created_at = ? WHERE topic = ?",
                     (old, "久未复习"))
        conn.commit()
    finally:
        conn.close()

    out = learning.reminders(user_id=0)
    by_topic = {r["topic"]: r for r in out["reminders"] if r["kind"] == "review"}
    assert by_topic["薄弱主题"]["priority"] == "high"
    assert by_topic["薄弱主题"]["suggested_level"] == "beginner"
    assert "正确率 0%" in by_topic["薄弱主题"]["reason"]
    assert by_topic["新主题"]["priority"] == "high"
    assert "样本不足" in by_topic["新主题"]["reason"]
    assert "已掌握" not in by_topic
    assert by_topic["久未复习"]["priority"] == "medium"
    assert "天前" in by_topic["久未复习"]["reason"]
    assert "别人薄弱" not in by_topic

    plan_items = [r for r in out["reminders"] if r["kind"] == "plan"]
    assert len(plan_items) == 1 and plan_items[0]["plan_id"] == plan_id
    assert plan_items[0]["done"] == 1 and plan_items[0]["total"] == 3
    assert plan_items[0]["next_step"] == "第二步"
    assert plan_items[0]["priority"] == "high"
    assert out["review_count"] == 3 and out["plan_count"] == 1 and out["total"] == 4

    out9 = learning.reminders(user_id=9)
    assert [r["topic"] for r in out9["reminders"]] == ["别人薄弱"]


def test_reminders_endpoint_and_notify_dedupe(client, test_db):
    for _ in range(3):
        learning.record_attempt(0, "薄弱主题", "beginner", "q", 0, 1, False)
    r = client.get("/learn/reminders")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1 and body["review_count"] == 1
    assert body["reminders"][0]["topic"] == "薄弱主题"

    # 后台 automations 循环可能已经先发过当天提醒，因此首次可能是 0 或 1；结果只能有一条
    first = client.post("/learn/reminders/notify")
    assert first.status_code == 200
    assert first.json()["notified"] in (0, 1)
    notes = notifications.list_notifications(user_id=0)
    assert len(notes) == 1 and notes[0]["text"].startswith("学习提醒：")
    assert "1 个主题待复习" in notes[0]["text"]
    assert client.post("/learn/reminders/notify").json() == {"notified": 0}
    assert len(notifications.list_notifications(user_id=0)) == 1
    # 其他用户没有提醒时不产生通知
    assert learning.notify_due_reminders(user_id=9) == 0
    assert learning.notify_due_reminders() == 0


def test_build_project_no_sources_returns_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: [])
    out = learning.build_project("RAG 实战")
    assert out["tasks"] == [] and out["deliverables"] == []
    assert "没有找到" in out["error"]


def test_build_project_returns_normalized_tasks(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    payload = ('{"title":"RAG 小助手","goal":"能做检索问答","scenario":"本地文档问答",'
               '"deliverables":["可运行的检索脚本","评测报告","","额外"],'
               '"tasks":[{"title":"准备数据","detail":"收集文档","acceptance":"能检索到片段"},'
               '{"title":"实现检索","detail":"向量+BM25"},{"title":""},"bad"],'
               '"acceptance":["回答带来源","负例不编造","第三","第四","第五"]}')
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: payload)

    out = learning.build_project("RAG 实战", level="advanced")

    assert out["title"] == "RAG 小助手"
    assert out["goal"] == "能做检索问答"
    assert out["scenario"] == "本地文档问答"
    assert out["deliverables"] == ["可运行的检索脚本", "评测报告", "额外"]
    assert [t["title"] for t in out["tasks"]] == ["准备数据", "实现检索"]
    assert out["tasks"][0]["acceptance"] == "能检索到片段"
    assert len(out["acceptance"]) == 4
    assert out["sources"] == RESULTS and out["level"] == "advanced"
    assert "error" not in out


def test_build_project_invalid_model_output_returns_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: "not json")
    out = learning.build_project("RAG 实战")
    assert "没有返回合法" in out["error"] and out["tasks"] == []


def test_build_project_model_error_returns_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)

    def boom(prompt, think=False):
        raise RuntimeError("down")

    monkeypatch.setattr(learning, "chat_with_llm", boom)
    out = learning.build_project("RAG 实战")
    assert "模型不可用" in out["error"] and out["sources"] == RESULTS


def test_learn_project_endpoint(client, monkeypatch):
    assert client.post("/learn/project", json={"topic": "  "}).status_code == 400
    assert client.post("/learn/project", json={"topic": "x", "level": "expert"}).status_code == 400
    assert client.post("/learn/project", json={"topic": "x", "top_k": 0}).status_code == 400
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: (
        '{"title":"RAG 小助手","goal":"g","scenario":"s",'
        '"deliverables":["d"],"tasks":[{"title":"t","detail":"x","acceptance":"a"}],'
        '"acceptance":["ok"]}'))
    r = client.post("/learn/project", json={"topic": "RAG 实战", "level": "intermediate"})
    assert r.status_code == 200
    data = r.json()
    assert data["title"] == "RAG 小助手" and data["tasks"][0]["title"] == "t"
    assert data["level"] == "intermediate" and data["sources"] == RESULTS


def test_build_report_aggregates_and_markdown(test_db):
    learning.record_attempt(0, "RAG 检索", "beginner", "q1", 0, 0, True)
    learning.record_attempt(0, "RAG 检索", "beginner", "q2", 0, 1, False)
    learning.record_attempt(0, "Agent", "advanced", "q3", 0, 0, True)
    plan_id = learning.save_plan(0, "RAG", "beginner", "RAG 学习计划", "目标", [
        {"title": "第一步", "task": "t1"}, {"title": "第二步", "task": "t2"},
    ])
    learning.set_plan_progress(plan_id, [0], user_id=0)
    done_id = learning.save_plan(0, "完成主题", "beginner", "完成计划", "",
                                 [{"title": "唯一", "task": "t"}])
    learning.set_plan_progress(done_id, [0], user_id=0)
    learning.record_attempt(9, "别人主题", "beginner", "q", 0, 1, False)

    report = learning.build_report(user_id=0)
    s = report["summary"]
    assert s["total_attempts"] == 3 and s["correct"] == 2
    assert s["accuracy"] == 0.6667 and s["topics"] == 2
    assert s["plans_total"] == 2 and s["plans_completed"] == 1 and s["plans_active"] == 1
    assert s["need_review"] == 2 and s["reminders"] == 3
    assert report["mastery"]["by_topic"]["RAG 检索"]["total"] == 2
    assert "别人主题" not in report["mastery"]["by_topic"]
    md = learning.report_markdown(report)
    assert "# 学习报告" in md and "## 主题掌握度" in md
    assert "| RAG 检索 | 2 | 1 | 50% |" in md
    assert "- RAG 学习计划（进行中，1/2，50%）" in md
    assert "- 完成计划（已完成，1/1，100%）" in md
    assert "别人主题" not in md

    empty = learning.report_markdown(learning.build_report(user_id=7))
    assert "暂无答题记录" in empty and "暂无学习计划" in empty


def test_report_endpoint_formats_and_isolation(client, test_db):
    learning.record_attempt(0, "RAG 检索", "beginner", "q1", 0, 0, True)
    learning.record_attempt(9, "别人主题", "beginner", "q", 0, 1, False)
    r = client.get("/learn/report")
    assert r.status_code == 200
    data = r.json()
    assert data["summary"]["total_attempts"] == 1
    assert "别人主题" not in data["mastery"]["by_topic"]

    md = client.get("/learn/report?format=markdown")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")
    assert "attachment" in md.headers["content-disposition"]
    assert "# 学习报告" in md.text and "RAG 检索" in md.text
    assert "别人主题" not in md.text
    assert client.get("/learn/report?format=xml").status_code == 400


def test_extract_json_handles_code_fence():
    raw = '```json\n{"explanation": "hi", "quiz": []}\n```'
    assert learning._extract_json(raw) == {"explanation": "hi", "quiz": []}


def test_extract_json_returns_none_for_garbage():
    assert learning._extract_json("not json") is None
    assert learning._extract_json("") is None


def test_extract_json_repairs_dirty_key_and_trailing_comma():
    raw = '{"title":"T","steps":[{" "title":"S1","goal":"g"},]}'
    data = learning._extract_json(raw)
    assert data["title"] == "T"
    assert data["steps"][0]["title"] == "S1"


def test_normalize_quiz_drops_invalid_questions():
    items = [
        {"question": "q1", "options": ["a", "b", "c", "d"], "answer_index": 2,
         "explanation": "e1"},
        {"question": "", "options": ["a", "b"], "answer_index": 0},
        {"question": "q2", "options": ["a"], "answer_index": 0},
        {"question": "q3", "options": ["a", "b"], "answer_index": 9},
        {"question": "q4", "options": ["a", "b"], "answer_index": "x"},
        "not a dict",
    ]
    out = learning._normalize_quiz(items)
    assert len(out) == 1
    assert out[0]["question"] == "q1" and out[0]["answer_index"] == 2


def test_build_lesson_no_sources_returns_message(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: [])
    out = learning.build_lesson("戚风蛋糕怎么烤", level="beginner")
    assert "没有找到" in out["explanation"]
    assert out["quiz"] == [] and out["sources"] == []


def test_build_lesson_returns_explanation_and_quiz(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    payload = ('{"explanation": "RAG 先检索再生成。", "key_points": ["检索", "生成"], '
               '"quiz": [{"question": "RAG 全称?", "options": ["A", "B", "C", "D"], '
               '"answer_index": 0, "explanation": "是 Retrieval-Augmented Generation"}]}')
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: payload)

    out = learning.build_lesson("RAG 是什么", level="intermediate")

    assert out["explanation"] == "RAG 先检索再生成。"
    assert out["key_points"] == ["检索", "生成"]
    assert len(out["quiz"]) == 1
    assert out["quiz"][0]["answer_index"] == 0
    assert out["sources"] == RESULTS
    assert out["level"] == "intermediate"


def test_build_lesson_model_error_returns_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)

    def boom(prompt, think=False):
        raise RuntimeError("ollama down")

    monkeypatch.setattr(learning, "chat_with_llm", boom)
    out = learning.build_lesson("RAG")
    assert "模型不可用" in out["error"]
    assert out["quiz"] == []


def test_build_lesson_invalid_model_output_returns_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: "not json")
    out = learning.build_lesson("RAG")
    assert "没有返回合法的学习内容" in out["error"]


def test_build_lesson_validates_topic_and_level(monkeypatch):
    with pytest.raises(ValueError):
        learning.build_lesson("   ")
    with pytest.raises(ValueError):
        learning.build_lesson("RAG", level="expert")


def test_learn_endpoint_success(client, monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm",
                        lambda prompt, think=False: '{"explanation":"讲解","key_points":["a"],"quiz":[]}')

    r = client.post("/learn", json={"topic": "RAG", "level": "beginner", "top_k": 3})

    assert r.status_code == 200
    body = r.json()
    assert body["explanation"] == "讲解"
    assert body["sources"][0]["document_id"] == 17


def test_learn_endpoint_validation(client):
    assert client.post("/learn", json={"topic": "   "}).status_code == 400
    assert client.post("/learn", json={"topic": "RAG", "level": "x"}).status_code == 400
    assert client.post("/learn", json={"topic": "RAG", "top_k": 0}).status_code == 400


def test_record_attempt_and_mastery(test_db):
    a = learning.record_attempt(0, "RAG", "beginner", "q1", 1, 1, True)
    b = learning.record_attempt(0, "RAG", "beginner", "q2", 0, 2, False)
    assert a and b and b > a
    m = learning.mastery()
    assert m["total"] == 2 and m["correct"] == 1
    assert m["accuracy"] == 0.5
    assert m["by_topic"]["RAG"] == {"total": 2, "correct": 1, "accuracy": 0.5}


def test_list_attempts_newest_first_and_user_scope(test_db):
    mine = learning.record_attempt(1, "RAG", "beginner", "q", 0, 0, True)
    learning.record_attempt(2, "Other", "beginner", "q", 1, 0, False)
    rows = learning.list_attempts(user_id=1)
    assert len(rows) == 1 and rows[0]["id"] == mine
    assert rows[0]["question"] == "q" and rows[0]["correct"] == 1
    assert learning.mastery(user_id=1)["total"] == 1


def test_mastery_empty(test_db):
    assert learning.mastery(user_id=999) == {
        "total": 0, "correct": 0, "accuracy": 0.0, "by_topic": {}
    }


def test_learn_attempt_endpoint_saves_correct_flag(client):
    r = client.post("/learn/attempts", json={
        "topic": "RAG", "level": "beginner", "question": "q1",
        "selected_index": 2, "answer_index": 2,
    })
    assert r.status_code == 200
    assert r.json()["correct"] is True
    r2 = client.post("/learn/attempts", json={
        "topic": "RAG", "level": "beginner", "question": "q2",
        "selected_index": 0, "answer_index": 1,
    })
    assert r2.json()["correct"] is False

    data = client.get("/learn/attempts").json()
    assert data["mastery"]["total"] == 2
    assert data["mastery"]["correct"] == 1
    assert len(data["attempts"]) == 2
    assert data["attempts"][0]["question"] == "q2"


def test_learn_attempt_validation(client):
    assert client.post("/learn/attempts", json={
        "topic": "RAG", "question": "   ", "selected_index": 0, "answer_index": 0,
    }).status_code == 400
    assert client.post("/learn/attempts", json={
        "topic": "RAG", "question": "q", "selected_index": -1, "answer_index": 0,
    }).status_code == 400
    assert client.get("/learn/attempts", params={"limit": 999}).status_code == 400


def test_review_plan_suggests_review_for_low_accuracy(test_db):
    for _ in range(3):
        learning.record_attempt(0, "RAG", "intermediate", "q", 0, 1, False)
    plan = learning.review_plan()
    item = plan["items"][0]
    assert item["topic"] == "RAG"
    assert item["accuracy"] == 0.0
    assert item["priority"] == "review"
    assert item["suggested_level"] == "beginner"
    assert plan["need_review"] == 1


def test_review_plan_mastered_suggests_higher_level(test_db):
    for _ in range(3):
        learning.record_attempt(0, "RAG", "beginner", "q", 1, 1, True)
    item = learning.review_plan()["items"][0]
    assert item["priority"] == "mastered"
    assert item["suggested_level"] == "intermediate"


def test_review_plan_practice_when_few_attempts(test_db):
    learning.record_attempt(0, "RAG", "beginner", "q", 1, 1, True)
    item = learning.review_plan()["items"][0]
    assert item["priority"] == "practice"
    assert item["suggested_level"] == "beginner"


def test_review_plan_sorted_by_accuracy_and_isolated(test_db):
    for _ in range(3):
        learning.record_attempt(1, "A", "beginner", "q", 0, 1, False)
    for _ in range(3):
        learning.record_attempt(1, "B", "beginner", "q", 1, 1, True)
    learning.record_attempt(2, "OTHER", "beginner", "q", 0, 1, False)
    plan = learning.review_plan(user_id=1)
    assert [x["topic"] for x in plan["items"]] == ["A", "B"]
    assert plan["items"][0]["accuracy"] < plan["items"][1]["accuracy"]


def test_review_plan_empty(test_db):
    assert learning.review_plan(user_id=999) == {
        "items": [], "total_topics": 0, "need_review": 0
    }


def test_learn_review_endpoint(client):
    for _ in range(3):
        client.post("/learn/attempts", json={
            "topic": "RAG", "level": "beginner", "question": "q",
            "selected_index": 0, "answer_index": 1,
        })
    r = client.get("/learn/review")
    assert r.status_code == 200
    body = r.json()
    assert body["total_topics"] == 1
    assert body["items"][0]["priority"] == "review"


def test_normalize_plan_steps_drops_invalid(monkeypatch):
    out = learning._normalize_plan_steps([
        {"title": "第一步", "goal": "g", "task": "t", "checkpoint": "c"},
        {"title": "  "}, "x", {},
    ])
    assert len(out) == 1
    assert out[0] == {"title": "第一步", "goal": "g", "task": "t", "checkpoint": "c"}


def test_build_plan_no_sources_returns_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: [])
    plan = learning.build_plan("不存在的主题")
    assert "没有找到" in plan["error"]
    assert plan["steps"] == []


def test_build_plan_returns_steps(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    payload = ('{"title": "RAG 入门计划", "goal": "能讲清 RAG 流程", "steps": ['
               '{"title": "第一步", "goal": "g", "task": "t", "checkpoint": "c"},'
               '{"title": "第二步", "goal": "g2", "task": "t2", "checkpoint": "c2"}]}')
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: payload)
    plan = learning.build_plan("RAG", level="beginner")
    assert plan["title"] == "RAG 入门计划"
    assert len(plan["steps"]) == 2
    assert plan["steps"][1]["title"] == "第二步"
    assert plan["sources"] == RESULTS


def test_build_plan_model_error(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    def boom(prompt, think=False):
        raise RuntimeError("down")
    monkeypatch.setattr(learning, "chat_with_llm", boom)
    assert "模型不可用" in learning.build_plan("RAG")["error"]


def test_build_plan_invalid_json_or_empty_steps(monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm", lambda prompt, think=False: "not json")
    assert "没有返回合法" in learning.build_plan("RAG")["error"]
    monkeypatch.setattr(learning, "chat_with_llm",
                        lambda prompt, think=False: '{"title":"t","goal":"g","steps":[]}')
    assert "没有可用步骤" in learning.build_plan("RAG")["error"]


def test_save_and_list_plans_user_isolated(test_db):
    pid = learning.save_plan(1, "RAG", "beginner", "RAG 计划", "目标",
                             [{"title": "s1", "goal": "g", "task": "t", "checkpoint": "c"}])
    learning.save_plan(2, "Other", "beginner", "Other 计划", "", [])
    plans = learning.list_plans(user_id=1)
    assert len(plans) == 1 and plans[0]["id"] == pid
    assert plans[0]["steps"][0]["title"] == "s1"
    assert plans[0]["title"] == "RAG 计划"


def test_learn_plan_endpoint_success_and_saves(client, monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm",
                        lambda prompt, think=False: '{"title":"T","goal":"G","steps":[{"title":"S1","goal":"g","task":"t","checkpoint":"c"}]}')
    r = client.post("/learn/plan", json={"topic": "RAG", "level": "beginner"})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] > 0 and body["steps"][0]["title"] == "S1"
    plans = client.get("/learn/plans").json()["plans"]
    assert len(plans) == 1 and plans[0]["title"] == "T"


def test_learn_plan_endpoint_error_not_saved(client, monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: [])
    r = client.post("/learn/plan", json={"topic": "无资料主题"})
    assert r.status_code == 200
    assert "没有找到" in r.json()["error"]
    assert client.get("/learn/plans").json()["plans"] == []


def test_learn_plan_endpoint_validation(client):
    assert client.post("/learn/plan", json={"topic": "   "}).status_code == 400
    assert client.post("/learn/plan", json={"topic": "RAG", "level": "x"}).status_code == 400
    assert client.get("/learn/plans", params={"limit": 999}).status_code == 400


def test_plan_progress_roundtrip_and_percent(test_db):
    pid = learning.save_plan(0, "RAG", "beginner", "T", "G", [
        {"title": "a"}, {"title": "b"}, {"title": "c"}, {"title": "d"}])
    plan = learning.set_plan_progress(pid, [2, 0, 2, 99, -1, "x"])
    assert plan["completed_steps"] == [0, 2]
    assert plan["progress"] == 0.5
    assert plan["steps"][0]["title"] == "a"
    assert learning.get_plan(pid)["progress"] == 0.5


def test_plan_progress_empty_and_invalid_id(test_db):
    pid = learning.save_plan(0, "RAG", "beginner", "T", "G", [{"title": "a"}, {"title": "b"}])
    assert learning.set_plan_progress(pid, [])["progress"] == 0.0
    assert learning.set_plan_progress(999999, [0]) is None
    assert learning.get_plan(999999) is None


def test_plan_progress_user_isolated(test_db):
    pid = learning.save_plan(1, "RAG", "beginner", "T", "G", [{"title": "a"}])
    assert learning.set_plan_progress(pid, [0], user_id=2) is None
    assert learning.get_plan(pid, user_id=2) is None
    assert learning.delete_plan(pid, user_id=2) is False
    assert learning.get_plan(pid, user_id=1)["progress"] == 0.0


def test_plan_detail_progress_delete_endpoints(client, monkeypatch):
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)
    monkeypatch.setattr(learning, "chat_with_llm",
                        lambda prompt, think=False: '{"title":"T","goal":"G","steps":[{"title":"S1"},{"title":"S2"}]}')
    pid = client.post("/learn/plan", json={"topic": "RAG"}).json()["id"]
    detail = client.get(f"/learn/plans/{pid}").json()
    assert detail["progress"] == 0.0 and len(detail["steps"]) == 2
    r = client.put(f"/learn/plans/{pid}/progress", json={"completed_steps": [0]})
    assert r.status_code == 200 and r.json()["progress"] == 0.5
    assert client.get(f"/learn/plans/{pid}").json()["completed_steps"] == [0]
    assert client.delete(f"/learn/plans/{pid}").status_code == 200
    assert client.get(f"/learn/plans/{pid}").status_code == 404
    assert client.delete(f"/learn/plans/{pid}").status_code == 404


def test_plan_progress_endpoint_404(client):
    assert client.put("/learn/plans/999999/progress", json={"completed_steps": [0]}).status_code == 404


def test_level_guides_have_distinct_strategies():
    guides = {level: learning.level_guide(level) for level in learning.LEVELS}
    assert guides["beginner"]["label"] == "入门"
    assert guides["advanced"]["label"] == "高阶"
    # 三个难度的面向对象/要求必须不同，不能只是换个名字
    assert len({g["focus"] for g in guides.values()}) == 3
    assert len({g["audience"] for g in guides.values()}) == 3
    with pytest.raises(ValueError):
        learning.level_guide("expert")


def test_prompt_includes_level_strategy(monkeypatch):
    captured = {}
    monkeypatch.setattr(learning, "hybrid_search", lambda **kw: RESULTS)

    def fake(prompt, think=False):
        captured["prompt"] = prompt
        return '{"explanation":"x","key_points":[],"quiz":[]}'

    monkeypatch.setattr(learning, "chat_with_llm", fake)
    learning.build_lesson("RAG", level="advanced")
    prompt = captured["prompt"]
    assert "面向对象：" in prompt and "讲解要求：" in prompt
    assert "篇幅要求：" in prompt
    assert learning.LEVEL_GUIDES["advanced"]["focus"] in prompt


def test_learn_levels_endpoint(client):
    r = client.get("/learn/levels")
    assert r.status_code == 200
    levels = r.json()["levels"]
    assert [x["level"] for x in levels] == list(learning.LEVELS)
    assert all(x.get("focus") and x.get("length") for x in levels)
