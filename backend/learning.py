"""学习讲解：基于知识库检索生成分级讲解 + 自测题。

小步 MVP：不引入新存储，一次请求返回讲解和 3 道选择题（含答案与解析），
并附带引用的知识库来源。失败（无检索结果 / 模型不可用 / JSON 不合法）返回
明确错误，不编造内容。
"""

import json
import re
import threading
from datetime import datetime, timedelta, timezone

from backend.hybrid_search import hybrid_search
from backend.llm import chat_with_llm
from backend import app_settings

_notify_lock = threading.Lock()

LEVELS = ("beginner", "intermediate", "advanced")
LEVEL_LABELS = {"beginner": "入门", "intermediate": "进阶", "advanced": "高阶"}

# 每个难度的讲解策略：明确面向谁、讲多深、用什么术语、怎么组织。
LEVEL_GUIDES = {
    "beginner": {
        "audience": "刚开始接触这个主题的初学者",
        "focus": "先讲清它是什么、解决什么问题，用生活化比喻和简单例子；避免公式和未解释的术语",
        "terms": "尽量用日常语言，必须出现的术语第一次出现时用一句话解释",
        "length": "250-400 字，分 2-3 段",
    },
    "intermediate": {
        "audience": "已经知道基本概念、想理解原理和实现的开发者",
        "focus": "讲清核心流程、关键步骤之间的因果关系和常见做法；给具体例子说明为什么这样做",
        "terms": "可以直接使用常见技术术语，但要讲清它们在流程里的作用",
        "length": "350-550 字，分 3 段",
    },
    "advanced": {
        "audience": "有实践经验的工程师，关注底层机制和工程取舍",
        "focus": "讲清底层机制、设计取舍、边界条件和常见坑；指出资料里提到的指标/参数及其意义",
        "terms": "可以使用专业术语和指标（如 embedding、chunk、hit@k），重点讲清原理和权衡",
        "length": "450-700 字，分 3-4 段",
    },
}


def level_guide(level):
    """返回某难度的讲解策略（面向谁/深度/术语/长度），非法难度抛 ValueError。"""
    if level not in LEVELS:
        raise ValueError("难度必须是 beginner / intermediate / advanced")
    g = LEVEL_GUIDES[level]
    return {"level": level, "label": LEVEL_LABELS[level], **g}


PROMPT_TEMPLATE = """你是一位耐心的技术老师。请只依据下面给出的知识库资料，为学生的主题做一段分级讲解，并出 3 道自测题。

主题：{topic}
难度：{level_label}
面向对象：{audience}
讲解要求：{focus}
术语要求：{terms}
篇幅要求：{length}
{memory}知识库资料：
{context}

只输出一个 JSON 对象，不要输出任何其他文字或代码块：
{{
  "explanation": "按上面的面向对象、讲解要求、术语要求和篇幅要求来写，可用换行分段",
  "key_points": ["要点1", "要点2", "要点3"],
  "quiz": [
    {{"question": "题目", "options": ["选项A", "选项B", "选项C", "选项D"], "answer_index": 0, "explanation": "为什么选这个"}}
  ]
}}

要求：
1. 严格依据资料，不要编造资料里没有的内容；资料不足时说明不足。
2. quiz 必须正好 3 题，每题 4 个选项，answer_index 是 0-3 的整数。
3. 使用中文；讲解必须符合上面的难度策略，不要只换个说法。
"""


def _extract_json(raw):
    """从模型输出里提取 JSON 对象；失败返回 None。"""
    if not raw:
        return None
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        # 模型偶尔会在 key 前后多写空格（如 " title": ...）或留下尾随逗号，
        # 先尝试修复再解析一次。
        try:
            data = json.loads(_repair_json(text[start:end + 1]))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def _repair_json(text):
    """修复模型输出里常见的 JSON 小毛病：key 内多余空格、尾随逗号。"""
    repaired = re.sub(r'"\s+([A-Za-z_][A-Za-z0-9_]*)"\s*:', r'"\1":', text)
    repaired = re.sub(r'"([A-Za-z_][A-Za-z0-9_]*)\s+"\s*:', r'"\1":', repaired)
    # 形如 {" "title": ...} 的脏 key（前引号后多了空格）
    repaired = re.sub(r'"\s+"([A-Za-z_][A-Za-z0-9_]*)"\s*:', r'"\1":', repaired)
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    return repaired


def _normalize_quiz(items):
    """校验并规范化自测题；不合法的题丢弃。"""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        options = [str(o).strip() for o in (item.get("options") or []) if str(o).strip()]
        try:
            idx = int(item.get("answer_index"))
        except (TypeError, ValueError):
            continue
        if not question or len(options) < 2 or not (0 <= idx < len(options)):
            continue
        out.append({
            "question": question,
            "options": options,
            "answer_index": idx,
            "explanation": str(item.get("explanation") or "").strip(),
        })
    return out


def _build_context(results):
    return "\n\n".join(
        f"[{i + 1}] {r.get('title') or '（无标题）'}：{(r.get('content') or '')[:400]}"
        for i, r in enumerate(results)
    )


def build_lesson(topic, level="beginner", top_k=3, user_id=None):
    """生成学习讲解与自测题。

    返回 {topic, level, explanation, key_points, quiz, sources}；
    无检索结果时 explanation 说明知识库没有相关内容、quiz 为空；
    模型不可用/输出不合法时返回 error 字段，不抛出。
    """
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("学习主题不能为空")
    if level not in LEVELS:
        raise ValueError("难度必须是 beginner / intermediate / advanced")
    top_k = max(1, min(int(top_k or 3), 10))

    results = hybrid_search(
        query=topic, top_k=top_k, use_rerank=app_settings.use_rerank(),
        user_id=user_id,
    )
    if not results:
        return {
            "topic": topic, "level": level,
            "explanation": "知识库中暂时没有找到与该主题相关的资料，无法生成讲解。",
            "key_points": [], "quiz": [], "sources": [],
        }

    guide = LEVEL_GUIDES[level]
    try:
        from backend import memory
        mem = memory.memory_prompt(user_id) if user_id is not None else ""
    except Exception:
        mem = ""
    prompt = PROMPT_TEMPLATE.format(
        topic=topic, level_label=LEVEL_LABELS[level], context=_build_context(results),
        audience=guide["audience"], focus=guide["focus"],
        terms=guide["terms"], length=guide["length"],
        memory=(mem + "\n") if mem else "",
    )
    try:
        raw = chat_with_llm(prompt, think=False)
    except Exception as exc:
        return {
            "topic": topic, "level": level,
            "explanation": "", "key_points": [], "quiz": [], "sources": results,
            "error": f"模型不可用：{type(exc).__name__}: {exc}",
        }

    data = _extract_json(raw)
    if not data:
        # 输出格式不对时重试一次（给模型更明确的格式提醒）
        try:
            raw = chat_with_llm(prompt + "\n\n注意：只输出一个合法 JSON 对象，不要代码块。",
                                think=False)
            data = _extract_json(raw)
        except Exception:
            data = None
    if not data:
        return {
            "topic": topic, "level": level,
            "explanation": "", "key_points": [], "quiz": [], "sources": results,
            "error": "模型没有返回合法的学习内容，请重试。",
        }

    key_points = data.get("key_points") or []
    if not isinstance(key_points, list):
        key_points = [str(key_points)]
    return {
        "topic": topic,
        "level": level,
        "explanation": str(data.get("explanation") or "").strip(),
        "key_points": [str(p) for p in key_points if str(p).strip()],
        "quiz": _normalize_quiz(data.get("quiz")),
        "sources": results,
    }


def record_attempt(user_id, topic, level, question, selected_index,
                   answer_index, correct):
    """保存一次自测作答，返回 attempt id。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO learning_attempts
               (user_id, topic, level, question, selected_index, answer_index, correct)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, (topic or "").strip() or "未命名主题", level or "beginner",
             question or "", selected_index, answer_index, 1 if correct else 0),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_attempts(user_id=None, limit=20):
    """最近答题记录（新的在前）；limit=0 返回全部。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = """SELECT id, topic, level, question, selected_index, answer_index,
                        correct, created_at FROM learning_attempts"""
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        sql += " ORDER BY id DESC"
        if limit > 0:
            sql += " LIMIT ?"
            args.append(limit)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def mastery(user_id=None):
    """掌握度统计：总答题数、正确数、正确率，以及按主题的正确率。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = "SELECT topic, correct FROM learning_attempts"
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    total = len(rows)
    correct = sum(1 for r in rows if r["correct"])
    by_topic = {}
    for r in rows:
        b = by_topic.setdefault(r["topic"], {"total": 0, "correct": 0})
        b["total"] += 1
        b["correct"] += 1 if r["correct"] else 0
    for b in by_topic.values():
        b["accuracy"] = round(b["correct"] / b["total"], 4) if b["total"] else 0.0
    return {
        "total": total,
        "correct": correct,
        "accuracy": round(correct / total, 4) if total else 0.0,
        "by_topic": by_topic,
    }


def review_plan(user_id=None):
    """基于答题记录给出复习建议：按正确率从低到高排序，并建议下一难度。

    纯规则（不调模型）：可测试、可解释。
    - 正确率 < 60%：重点复习，建议回到基础难度
    - 60%–79%：巩固，保持当前难度
    - ≥ 80% 且至少 3 题：已掌握，建议挑战更高难度
    - 答题少于 3 题：样本不足，先多练几题
    """
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = "SELECT topic, level, correct FROM learning_attempts ORDER BY id"
        args = []
        if user_id is not None:
            sql = ("SELECT topic, level, correct FROM learning_attempts "
                   "WHERE user_id = ? ORDER BY id")
            args.append(user_id)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()

    topics = {}
    for r in rows:
        topic = r["topic"]
        b = topics.setdefault(topic, {"total": 0, "correct": 0, "level": "beginner"})
        b["total"] += 1
        b["correct"] += 1 if r["correct"] else 0
        if r["level"] in LEVELS:
            b["level"] = r["level"]

    items = []
    for topic, b in topics.items():
        total, correct = b["total"], b["correct"]
        accuracy = round(correct / total, 4) if total else 0.0
        level = b["level"]
        if total < 3:
            priority, action = "practice", "样本不足，建议多练几题"
            suggested = level
        elif accuracy < 0.6:
            priority, action = "review", "重点复习，建议重新看基础讲解"
            suggested = "beginner"
        elif accuracy < 0.8:
            priority, action = "consolidate", "巩固，建议再看一遍要点"
            suggested = level
        else:
            priority, action = "mastered", "已掌握，可挑战更高难度"
            idx = LEVELS.index(level) if level in LEVELS else 0
            suggested = LEVELS[min(idx + 1, len(LEVELS) - 1)]
        items.append({
            "topic": topic,
            "level": level,
            "suggested_level": suggested,
            "total": total,
            "correct": correct,
            "accuracy": accuracy,
            "priority": priority,
            "action": action,
        })
    # 正确率低的优先；同正确率时题量多的优先
    items.sort(key=lambda x: (x["accuracy"], -x["total"], x["topic"]))
    return {
        "items": items,
        "total_topics": len(items),
        "need_review": sum(1 for x in items if x["priority"] in ("review", "practice")),
    }


def _parse_utc(value):
    """解析 SQLite CURRENT_TIMESTAMP / ISO 时间，返回带 UTC 时区的 datetime；失败返回 None。"""
    if not value:
        return None
    try:
        text = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def reminders(user_id=None, stale_days=3, now=None):
    """规则驱动的学习提醒：薄弱/样本不足/久未复习的主题 + 未完成的学习计划。

    纯规则不调模型，便于测试；now 可注入（默认当前 UTC 时间）。
    """
    from backend.database import get_connection
    now = now or datetime.now(timezone.utc)
    conn = get_connection()
    try:
        sql = "SELECT topic, level, correct, created_at FROM learning_attempts"
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        sql += " ORDER BY id"
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()

    topics = {}
    for r in rows:
        b = topics.setdefault(r["topic"], {
            "total": 0, "correct": 0, "level": "beginner", "last_at": None,
        })
        b["total"] += 1
        b["correct"] += 1 if r["correct"] else 0
        if r["level"] in LEVELS:
            b["level"] = r["level"]
        ts = _parse_utc(r["created_at"])
        if ts and (b["last_at"] is None or ts > b["last_at"]):
            b["last_at"] = ts

    items = []
    for topic, b in topics.items():
        total, correct = b["total"], b["correct"]
        accuracy = round(correct / total, 4) if total else 0.0
        level = b["level"]
        stale = bool(
            b["last_at"] and (now - b["last_at"]) > timedelta(days=stale_days)
        )
        days = max(0, (now - b["last_at"]).days) if b["last_at"] else None
        if total < 3:
            priority, suggested = "high", level
            reason = f"已答 {total} 题，样本不足，建议多练几题"
        elif accuracy < 0.6:
            priority, suggested = "high", "beginner"
            reason = f"正确率 {round(accuracy * 100)}%，建议重新看基础讲解并重做自测"
        elif stale:
            priority = "medium" if accuracy >= 0.8 else "high"
            suggested = level
            reason = f"上次练习在 {days} 天前，建议复习巩固"
        else:
            continue
        items.append({
            "kind": "review",
            "priority": priority,
            "topic": topic,
            "suggested_level": suggested,
            "accuracy": accuracy,
            "total": total,
            "correct": correct,
            "days_since": days,
            "reason": reason,
        })

    for plan in list_plans(user_id=user_id, limit=50):
        steps = plan.get("steps") or []
        total = len(steps)
        completed = set(
            i for i in (plan.get("completed_steps") or [])
            if isinstance(i, int) and 0 <= i < total
        )
        done = len(completed)
        if not total or done >= total:
            continue
        progress = round(done / total, 4)
        next_index = next((i for i in range(total) if i not in completed), 0)
        next_step = steps[next_index] if next_index < total else {}
        next_title = ""
        if isinstance(next_step, dict):
            next_title = str(next_step.get("title") or next_step.get("task") or "")[:120]
        items.append({
            "kind": "plan",
            "priority": "high" if progress < 0.5 else "medium",
            "plan_id": plan.get("id"),
            "topic": plan.get("topic") or "",
            "title": plan.get("title") or plan.get("topic") or "",
            "suggested_level": plan.get("level") or "beginner",
            "done": done,
            "total": total,
            "progress": progress,
            "next_step": next_title,
            "reason": f"还有 {total - done} 步未完成（已完成 {done}/{total}）",
        })

    order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda x: (
        order.get(x.get("priority"), 9),
        x.get("kind") != "review",
        x.get("topic") or x.get("title") or "",
    ))
    return {
        "reminders": items,
        "total": len(items),
        "review_count": sum(1 for x in items if x["kind"] == "review"),
        "plan_count": sum(1 for x in items if x["kind"] == "plan"),
    }


def notify_due_reminders(user_id=None, now=None):
    """把学习提醒写入站内通知（每个用户每天最多一条）；返回新增通知数。"""
    from backend import notifications
    from backend.database import get_connection
    now = now or datetime.now(timezone.utc)
    if user_id is None:
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT user_id FROM learning_attempts UNION "
                "SELECT user_id FROM learning_plans"
            ).fetchall()
        finally:
            conn.close()
        users = [r["user_id"] if r["user_id"] is not None else 0 for r in rows]
    else:
        users = [user_id]

    today_start = now.strftime("%Y-%m-%d 00:00:00")
    created = 0
    for uid in sorted(set(users)):
        data = reminders(user_id=uid, now=now)
        if not data["total"]:
            continue
        # 后台循环与手动“发送到通知中心”可能并发，加锁避免同一天重复写入
        with _notify_lock:
            conn = get_connection()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) c FROM notifications WHERE user_id = ? "
                    "AND text LIKE '学习提醒：%' AND created_at >= ?",
                    (uid, today_start),
                ).fetchone()
            finally:
                conn.close()
            if row and row["c"]:
                continue
            parts = []
            if data["review_count"]:
                parts.append(f"{data['review_count']} 个主题待复习")
            if data["plan_count"]:
                parts.append(f"{data['plan_count']} 个学习计划未完成")
            notifications.add(
                uid, "学习提醒：" + "，".join(parts) + "。打开知识库查看提醒。")
            created += 1
    return created


PLAN_PROMPT_TEMPLATE = """你是一位耐心的技术老师。请只依据下面给出的知识库资料，为主题制定一个循序渐进的学习计划。

主题：{topic}
难度：{level_label}
知识库资料：
{context}

只输出一个 JSON 对象，不要输出其他文字或代码块：
{{
  "title": "学习计划标题（不超过 30 字）",
  "goal": "学完后能做什么（一句话）",
  "steps": [
    {{"title": "步骤标题", "goal": "这一步的目标", "task": "具体学习任务（一句话）", "checkpoint": "怎么检验学会了"}}
  ]
}}

要求：
1. 严格依据资料，不要编造资料里没有的内容；资料不足时说明不足。
2. steps 给 3-5 步，由浅入深、循序渐进，每步都有 title/goal/task/checkpoint。
3. 全程使用中文。
"""


def _normalize_plan_steps(items):
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        out.append({
            "title": title,
            "goal": str(item.get("goal") or "").strip(),
            "task": str(item.get("task") or "").strip(),
            "checkpoint": str(item.get("checkpoint") or "").strip(),
        })
    return out


def build_plan(topic, level="beginner", top_k=3, user_id=None):
    """生成学习计划（不落库）。返回 {topic, level, title, goal, steps, sources}。"""
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("学习主题不能为空")
    if level not in LEVELS:
        raise ValueError("难度必须是 beginner / intermediate / advanced")
    top_k = max(1, min(int(top_k or 3), 10))
    results = hybrid_search(query=topic, top_k=top_k,
                            use_rerank=app_settings.use_rerank(), user_id=user_id)
    if not results:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "steps": [], "sources": [],
                "error": "知识库中暂时没有找到与该主题相关的资料，无法生成学习计划。"}
    prompt = PLAN_PROMPT_TEMPLATE.format(
        topic=topic, level_label=LEVEL_LABELS[level], context=_build_context(results))
    try:
        raw = chat_with_llm(prompt, think=False)
    except Exception as exc:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "steps": [], "sources": results,
                "error": f"模型不可用：{type(exc).__name__}: {exc}"}
    data = _extract_json(raw)
    if not data:
        # 输出格式不对时重试一次（给模型更明确的格式提醒）
        try:
            raw = chat_with_llm(prompt + "\n\n注意：只输出一个合法 JSON 对象，不要代码块。",
                                think=False)
            data = _extract_json(raw)
        except Exception:
            data = None
    if not data:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "steps": [], "sources": results,
                "error": "模型没有返回合法的学习计划，请重试。"}
    steps = _normalize_plan_steps(data.get("steps"))
    if not steps:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "steps": [], "sources": results,
                "error": "模型返回的学习计划没有可用步骤，请重试。"}
    return {
        "topic": topic, "level": level,
        "title": str(data.get("title") or topic).strip(),
        "goal": str(data.get("goal") or "").strip(),
        "steps": steps, "sources": results,
    }


PROJECT_PROMPT_TEMPLATE = """你是一位注重实践的技术导师。请只依据下面给出的知识库资料，为主题设计一个小而完整的项目实战任务。

主题：{topic}
难度：{level_label}
知识库资料：
{context}

只输出一个 JSON 对象，不要输出其他文字或代码块：
{{
  "title": "实战项目标题（不超过 30 字）",
  "goal": "完成后能做什么（一句话）",
  "scenario": "项目背景/使用场景（1-2 句）",
  "deliverables": ["可验收的产物 1", "可验收的产物 2"],
  "tasks": [
    {{"title": "任务标题", "detail": "具体要做的事", "acceptance": "怎么验收这一步"}}
  ],
  "acceptance": ["整体验收标准 1", "整体验收标准 2"]
}}

要求：
1. 严格依据资料，不要编造资料里没有的技术细节；资料不足时在 goal 里说明。
2. tasks 给 3-5 步，由准备到实现再到验收；deliverables 与 acceptance 各 2-4 条。
3. 难度适配：{level_focus}
4. 全程使用中文。
"""


def _normalize_str_list(items, limit=4):
    out = []
    for item in items if isinstance(items, list) else []:
        text = str(item or "").strip()
        if text:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _normalize_project_tasks(items):
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        out.append({
            "title": title,
            "detail": str(item.get("detail") or "").strip(),
            "acceptance": str(item.get("acceptance") or "").strip(),
        })
        if len(out) >= 6:
            break
    return out


def build_project(topic, level="beginner", top_k=3, user_id=None):
    """生成项目实战任务（不落库）。返回 {topic, level, title, goal, scenario, deliverables, tasks, acceptance, sources}。"""
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("学习主题不能为空")
    if level not in LEVELS:
        raise ValueError("难度必须是 beginner / intermediate / advanced")
    top_k = max(1, min(int(top_k or 3), 10))
    results = hybrid_search(query=topic, top_k=top_k,
                            use_rerank=app_settings.use_rerank(), user_id=user_id)
    if not results:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "scenario": "", "deliverables": [], "tasks": [], "acceptance": [],
                "sources": [],
                "error": "知识库中暂时没有找到与该主题相关的资料，无法生成实战项目。"}
    guide = LEVEL_GUIDES[level]
    prompt = PROJECT_PROMPT_TEMPLATE.format(
        topic=topic, level_label=LEVEL_LABELS[level],
        context=_build_context(results),
        level_focus=guide.get("focus", ""))
    try:
        raw = chat_with_llm(prompt, think=False)
    except Exception as exc:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "scenario": "", "deliverables": [], "tasks": [], "acceptance": [],
                "sources": results,
                "error": f"模型不可用：{type(exc).__name__}: {exc}"}
    data = _extract_json(raw)
    if not data:
        try:
            raw = chat_with_llm(prompt + "\n\n注意：只输出一个合法 JSON 对象，不要代码块。",
                                think=False)
            data = _extract_json(raw)
        except Exception:
            data = None
    if not data:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "scenario": "", "deliverables": [], "tasks": [], "acceptance": [],
                "sources": results,
                "error": "模型没有返回合法的实战项目，请重试。"}
    tasks = _normalize_project_tasks(data.get("tasks"))
    if not tasks:
        return {"topic": topic, "level": level, "title": topic, "goal": "",
                "scenario": "", "deliverables": [], "tasks": [], "acceptance": [],
                "sources": results,
                "error": "模型返回的实战项目没有可用任务，请重试。"}
    return {
        "topic": topic, "level": level,
        "title": str(data.get("title") or topic).strip(),
        "goal": str(data.get("goal") or "").strip(),
        "scenario": str(data.get("scenario") or "").strip(),
        "deliverables": _normalize_str_list(data.get("deliverables")),
        "tasks": tasks,
        "acceptance": _normalize_str_list(data.get("acceptance")),
        "sources": results,
    }


def save_plan(user_id, topic, level, title, goal, steps, sources=None):
    """保存学习计划，返回 plan_id。"""
    import json as _json
    from backend.database import get_connection
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO learning_plans (user_id, topic, level, title, goal, steps)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, (topic or "").strip(), level or "beginner",
             title or topic or "", goal or "",
             _json.dumps(steps or [], ensure_ascii=False)),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _parse_plan_row(row):
    import json as _json
    d = dict(row)
    try:
        d["steps"] = _json.loads(d.get("steps") or "[]")
    except Exception:
        d["steps"] = []
    try:
        d["completed_steps"] = _json.loads(d.get("completed_steps") or "[]")
    except Exception:
        d["completed_steps"] = []
    total = len(d["steps"])
    done = len([i for i in d["completed_steps"] if isinstance(i, int) and 0 <= i < total])
    d["progress"] = round(done / total, 4) if total else 0.0
    return d


def list_plans(user_id=None, limit=10):
    """最近学习计划（含 steps），新的在前。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = """SELECT id, topic, level, title, goal, steps, completed_steps, created_at
                 FROM learning_plans"""
        args = []
        if user_id is not None:
            sql += " WHERE user_id = ?"
            args.append(user_id)
        sql += " ORDER BY id DESC"
        if limit > 0:
            sql += " LIMIT ?"
            args.append(limit)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [_parse_plan_row(r) for r in rows]


def get_plan(plan_id, user_id=None):
    """取一个学习计划（含 steps/completed_steps/progress）；不存在或不属于该用户返回 None。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = """SELECT id, topic, level, title, goal, steps, completed_steps, created_at
                 FROM learning_plans WHERE id = ?"""
        args = [plan_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        row = conn.execute(sql, args).fetchone()
    finally:
        conn.close()
    return _parse_plan_row(row) if row else None


def set_plan_progress(plan_id, completed_steps, user_id=None):
    """保存已完成步骤下标（去重、排序、过滤越界）；返回更新后的计划，找不到返回 None。"""
    import json as _json
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = "SELECT id, steps FROM learning_plans WHERE id = ?"
        args = [plan_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        row = conn.execute(sql, args).fetchone()
        if row is None:
            return None
        try:
            steps = _json.loads(row["steps"] or "[]")
        except Exception:
            steps = []
        clean = sorted({int(i) for i in (completed_steps or [])
                        if isinstance(i, int) or str(i).isdigit()})
        clean = [i for i in clean if 0 <= i < len(steps)]
        conn.execute(
            "UPDATE learning_plans SET completed_steps = ? WHERE id = ?",
            (_json.dumps(clean), plan_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_plan(plan_id, user_id=user_id)


def build_report(user_id=None, now=None):
    """学习报告：汇总掌握度、复习建议、学习提醒与学习计划进度（不落库、不调模型）。"""
    now = now or datetime.now(timezone.utc)
    stats = mastery(user_id=user_id)
    review = review_plan(user_id=user_id)
    rem = reminders(user_id=user_id, now=now)
    plan_items = []
    for plan in list_plans(user_id=user_id, limit=50):
        steps = plan.get("steps") or []
        total = len(steps)
        completed = set(
            i for i in (plan.get("completed_steps") or [])
            if isinstance(i, int) and 0 <= i < total
        )
        done = len(completed)
        plan_items.append({
            "id": plan.get("id"),
            "title": plan.get("title") or plan.get("topic") or "",
            "topic": plan.get("topic") or "",
            "level": plan.get("level") or "beginner",
            "done": done,
            "total": total,
            "progress": round(done / total, 4) if total else 0.0,
            "completed": bool(total) and done >= total,
            "created_at": plan.get("created_at"),
        })
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "summary": {
            "total_attempts": stats["total"],
            "correct": stats["correct"],
            "accuracy": stats["accuracy"],
            "topics": len(stats["by_topic"]),
            "plans_total": len(plan_items),
            "plans_completed": sum(1 for p in plan_items if p["completed"]),
            "plans_active": sum(1 for p in plan_items if not p["completed"]),
            "need_review": review["need_review"],
            "reminders": rem["total"],
        },
        "mastery": stats,
        "review": review,
        "reminders": rem,
        "plans": plan_items,
    }


def report_markdown(report):
    """把 build_report 的结果渲染为 Markdown 学习报告。"""
    s = report["summary"]
    lines = ["# 学习报告", "", f"> 生成时间：{report['generated_at']}（UTC）", ""]
    lines += [
        "## 总览", "",
        f"- 答题总数：{s['total_attempts']}（正确 {s['correct']}，正确率 {round(s['accuracy'] * 100)}%）",
        f"- 学习主题：{s['topics']} 个",
        f"- 学习计划：共 {s['plans_total']} 个（已完成 {s['plans_completed']}，进行中 {s['plans_active']}）",
        f"- 需复习主题：{s['need_review']} 个 · 学习提醒：{s['reminders']} 项", "",
    ]
    lines += ["## 主题掌握度", ""]
    topics = report["mastery"].get("by_topic") or {}
    if not topics:
        lines += ["暂无答题记录。", ""]
    else:
        lines += ["| 主题 | 答题 | 正确 | 正确率 |", "|---|---|---|---|"]
        for topic in sorted(topics, key=lambda t: (
                topics[t]["accuracy"], -topics[t]["total"], t)):
            b = topics[topic]
            lines.append(
                f"| {topic} | {b['total']} | {b['correct']} | "
                f"{round(b['accuracy'] * 100)}% |")
        lines.append("")
    lines += ["## 复习建议", ""]
    review_items = report["review"].get("items") or []
    if not review_items:
        lines += ["暂无复习建议。", ""]
    else:
        for item in review_items:
            lines.append(
                f"- **{item['topic']}**（{item['priority']}）：{item['action']}，"
                f"建议难度 {item['suggested_level']}"
                f"（正确率 {round(item['accuracy'] * 100)}%，"
                f"{item['correct']}/{item['total']}）")
        lines.append("")
    lines += ["## 学习提醒", ""]
    reminders_list = report["reminders"].get("reminders") or []
    if not reminders_list:
        lines += ["暂无学习提醒。", ""]
    else:
        for item in reminders_list:
            if item["kind"] == "plan":
                text = f"- [计划] {item.get('title') or item.get('topic')}：{item['reason']}"
                if item.get("next_step"):
                    text += f"；下一步：{item['next_step']}"
                lines.append(text)
            else:
                lines.append(
                    f"- [复习] {item['topic']}：{item['reason']}"
                    f"（建议难度：{item['suggested_level']}）")
        lines.append("")
    lines += ["## 学习计划", ""]
    if not report["plans"]:
        lines += ["暂无学习计划。", ""]
    else:
        for plan in report["plans"]:
            status = "已完成" if plan["completed"] else "进行中"
            lines.append(
                f"- {plan['title']}（{status}，{plan['done']}/{plan['total']}，"
                f"{round(plan['progress'] * 100)}%）")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def delete_plan(plan_id, user_id=None):
    """删除学习计划；不存在/不属于该用户返回 False。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        sql = "DELETE FROM learning_plans WHERE id = ?"
        args = [plan_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        cur = conn.execute(sql, args)
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
