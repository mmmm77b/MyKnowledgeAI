"""把一篇文章变成结构化笔记（"老师讲一遍"）。

复用 backend/llm.py 的 Ollama 调用，要求模型只返回 JSON。
Ollama 不可用或返回不合法时返回 None，不阻断入库流程。
"""

import json
import re

from backend.llm import chat_with_llm

MAX_INPUT_CHARS = 6000

PROMPT_TEMPLATE = """你是一名 AI 技术领域的老师，正在给学生讲一篇刚读到的文章。

请阅读下面的文章，然后只输出一个 JSON 对象，不要输出任何多余文字、不要用 markdown 代码块包裹。

JSON 格式：
{{
  "tldr": "一句话说清这篇文章讲了什么（不超过 40 字）",
  "problem": "它想解决什么问题（不超过 60 字）",
  "points": ["核心知识点 1", "核心知识点 2", "核心知识点 3"],
  "lecture": "像老师一样讲解，200-400 字，分 2-3 段，讲清原理和它的意义",
  "tags": ["标签1", "标签2"],
  "difficulty": "入门 / 进阶 / 高阶 三选一",
  "domain": "所属领域，如：RAG / 后端 / 前端 / 数据库 / 机器学习 / 算法 / 工程实践 / 其他",
  "scenario": "适用场景一句话，如：做知识库问答系统时参考 / 面试准备 / 课程作业"
}}

要求：
1. 严格依据文章内容，不要编造文中没有的信息。
2. points 给 3-6 条，每条一句话。
3. difficulty 只能从「入门 / 进阶 / 高阶」里选一个。
4. 全程使用中文。

文章标题：{title}

文章正文：
{text}
"""


def _extract_json(raw):
    """模型可能加废话或代码块，尽量把 JSON 抠出来。"""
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
        return None
    return data if isinstance(data, dict) else None


def build_note(title, text):
    """生成笔记。失败返回 None。"""
    text = (text or "").strip()
    if len(text) < 100:
        return None

    prompt = PROMPT_TEMPLATE.format(
        title=title or "（无标题）",
        text=text[:MAX_INPUT_CHARS],
    )

    try:
        raw = chat_with_llm(prompt)
    except Exception as exc:
        print("生成笔记失败（模型不可用）：", exc)
        return None

    note = _extract_json(raw)
    if note is None:
        print("生成笔记失败：模型没有返回合法 JSON")
        return None

    # 补齐缺失字段，避免前端拿不到 key
    note.setdefault("tldr", "")
    note.setdefault("problem", "")
    note.setdefault("points", [])
    note.setdefault("lecture", "")
    note.setdefault("tags", [])
    note.setdefault("difficulty", "")
    note.setdefault("domain", "")
    note.setdefault("scenario", "")
    if not isinstance(note["points"], list):
        note["points"] = [str(note["points"])]
    if not isinstance(note["tags"], list):
        note["tags"] = [str(note["tags"])]
    return note


if __name__ == "__main__":
    demo = (
        "RAG 是检索增强生成的缩写。它先从知识库里检索相关片段，"
        "再把片段拼进提示词交给大模型，从而减少模型编造内容。"
        "相比微调，RAG 更新知识只需要更新库，不需要重新训练。"
    )
    print(json.dumps(build_note("什么是 RAG", demo), ensure_ascii=False, indent=2))
