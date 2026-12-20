"""内容匹配判定：对照用户主线，判断内容「匹配 / 待分类 / 跳过」。

- 规则层（快、零成本）：明显广告垃圾 → 跳过；主线关键词和内容标签/领域/摘要重合 → 匹配。
- LLM 层（可选，MKAI_CONTENT_JUDGE=1 开）：拿不准时让模型判断并生成推荐理由。
"""

import json
import os
import re

# 明显垃圾/广告的特征词（标题里出现就跳过）
SPAM_WORDS = ("广告", "优惠券", "满减", "抽奖", "领红包", "推广", "秒杀", "砍价")

# 主线 → 关键词表（mainline 里出现这些词就认为关注对应领域）
MAINLINE_KEYWORDS = {
    "RAG": ("rag", "检索增强", "知识库", "向量", "embedding"),
    "Agent": ("agent", "智能体", "langgraph", "工具调用"),
    "后端": ("fastapi", "python", "后端", "sql", "redis", "postgres"),
    "前端": ("前端", "javascript", "vue", "react"),
    "数据库": ("数据库", "sql", "索引", "存储"),
    "机器学习": ("机器学习", "深度学习", "模型", "训练"),
    "算法": ("算法", "数据结构"),
    "大赛": ("比赛", "竞赛", "项目", "开源"),
    "英语": ("英语", "四级", "单词", "听力"),
    "求职": ("面试", "简历", "求职", "实习"),
}


def judge_spam(title, text):
    """规则判垃圾：标题/开头出现广告词 → True。"""
    head = ((title or "") + " " + (text or "")[:200]).lower()
    return any(w in head for w in SPAM_WORDS)


def _mainline_focus(mainline):
    """从主线文本里挑出关注领域关键词。"""
    if not mainline:
        return set()
    m = mainline.lower()
    return {k for k, words in MAINLINE_KEYWORDS.items() if any(w in m for w in words)}


def judge(content_title, note, mainline=None, use_llm=None):
    """判定内容。返回 {"verdict", "reason", "recommend"}。

    verdict: "match" / "pending" / "skip"
    """
    title = content_title or ""
    note = note or {}

    if judge_spam(title, note.get("tldr", "")):
        return {"verdict": "skip", "reason": "疑似广告/垃圾内容", "recommend": ""}

    focus = _mainline_focus(mainline)
    if not focus:
        return {"verdict": "pending", "reason": "还没设置主线，先放待分类", "recommend": ""}

    # 内容侧关键词
    content_side = " ".join([
        title,
        note.get("tldr", ""),
        note.get("domain", ""),
        " ".join(note.get("tags", []) or []),
        note.get("problem", ""),
    ]).lower()

    matched = [k for k in focus if any(w in content_side for w in MAINLINE_KEYWORDS.get(k, ()))]
    if matched:
        reason = f"与主线相关（{', '.join(matched)}）"
        return {"verdict": "match", "reason": reason, "recommend": _make_recommend(note, matched)}

    # 拿不准 → 可选 LLM 判定；默认按「内容有效但不匹配」进待分类
    if use_llm is None:
        use_llm = os.environ.get("MKAI_CONTENT_JUDGE") == "1"
    if use_llm:
        llm = _llm_judge(title, note, mainline)
        if llm:
            return llm

    return {"verdict": "pending", "reason": "内容有效但不匹配当前主线", "recommend": ""}


def _make_recommend(note, matched):
    """生成推荐摘要（给前端展示）。"""
    tldr = note.get("tldr", "") or "这篇内容"
    domain = note.get("domain", "") or "相关领域"
    diff = note.get("difficulty", "") or ""
    tail = f"，难度{diff}" if diff else ""
    return f"推荐：{tldr}（{domain}{tail}）——贴合你的主线（{', '.join(matched)}）"


def _llm_judge(title, note, mainline):
    """可选：用模型判定 + 生成推荐理由。失败返回 None（回退规则结果）。"""
    try:
        from backend.llm import chat_with_llm
        prompt = (
            "你是内容筛选助手。用户的当前主线是：\n{mainline}\n\n"
            "内容标题：{title}\n"
            "内容摘要：{tldr}\n"
            "领域：{domain}\n"
            "难度：{difficulty}\n\n"
            "请只输出 JSON：{{\"verdict\": \"match/pending/skip\", "
            "\"reason\": \"一句话理由\", \"recommend\": \"若 match，给一句推荐语；否则空\"}}"
        ).format(mainline=mainline or "（未设置）", title=title,
                 tldr=note.get("tldr", ""), domain=note.get("domain", ""),
                 difficulty=note.get("difficulty", ""))
        raw = chat_with_llm(prompt)
        start, end = raw.find("{"), raw.rfind("}")
        data = json.loads(raw[start:end + 1]) if start != -1 and end > start else None
        verdict = (data or {}).get("verdict")
        if verdict in ("match", "pending", "skip"):
            return {"verdict": verdict, "reason": data.get("reason", ""),
                    "recommend": data.get("recommend", "")}
    except Exception:
        pass
    return None
