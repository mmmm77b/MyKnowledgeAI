"""RAG 问答：检索 -> 组装上下文 -> 调模型。

提供两个入口：
- answer_question()        一次性返回完整回答（老接口用）
- answer_question_stream() 流式返回事件：先给引用来源，再逐字吐回答

支持多轮对话：传入 session_id / history，会把最近几轮历史拼进 prompt。
检索默认用混合检索（关键词 + 向量 RRF 融合），比纯向量更稳。
"""

from backend.hybrid_search import hybrid_search
from backend.llm import chat_with_llm, chat_with_llm_stream
from backend import session_store
import os

# 是否开启 LLM 重排（默认开；MKAI_RERANK=0 可关，调试/省时间用）
USE_RERANK = os.environ.get("MKAI_RERANK", "1") != "0"


PROMPT_TEMPLATE = """你是一个个人知识库 AI 助手。

请严格根据下面提供的知识库资料回答用户问题。

要求：
1. 优先依据知识库资料回答。
2. 不要编造资料中没有的信息。
3. 如果资料不足以回答，请明确说明知识库信息不足。
4. 使用清晰、自然的中文回答。
5. 如果存在对话历史，请结合上下文理解用户的追问（比如"那第二种呢"）。
6. **每句用到资料的话，句末用 [编号] 标注来源**（比如：RAG 是检索增强生成 [1]）。只能引用下面「知识库资料」里给过的编号，不要编新编号；没用资料的话不用标。

【对话历史】
{history}

【知识库资料】
{context}

【用户问题】
{question}

请开始回答：
"""

NO_RESULT_ANSWER = "知识库中暂时没有找到相关内容。"

import re as _re

_CITATION_RE = _re.compile(r"\[(\d{1,2})\]")


def parse_citations(answer, results):
    """从回答文本里解析 [n] 引用标记 → 映射回 sources。

    返回 [{n: 1, chunk_id, document_id, score, snippet}]（按 n 升序）。
    只保留指向有效 sources 的 n；没有就返回 []。
    """
    if not answer or not results:
        return []
    seen = set()
    for m in _CITATION_RE.finditer(answer):
        n = int(m.group(1))
        if 1 <= n <= len(results):
            seen.add(n)
    out = []
    for n in sorted(seen):
        r = results[n - 1]
        out.append({
            "n": n,
            "chunk_id": r.get("chunk_id"),
            "document_id": r.get("document_id"),
            "score": r.get("score"),
            "snippet": (r.get("content") or "")[:120],
        })
    return out


def _build_context(results):
    """把检索出来的多条文本拼成一段上下文。编号 [1] [2] … 供模型引用。"""
    return "\n\n".join(
        [f"[{index + 1}] {item['content']}" for index, item in enumerate(results)]
    )


def _build_history(history):
    """把 [{'role','content'}, ...] 拼成对话文本。"""
    if not history:
        return "（无）"
    lines = []
    for msg in history:
        who = "用户" if msg["role"] == "user" else "助手"
        lines.append(f"{who}：{msg['content']}")
    return "\n".join(lines)


def _build_prompt(question, results, history=None):
    return PROMPT_TEMPLATE.format(
        history=_build_history(history),
        context=_build_context(results),
        question=question,
    )


def answer_question(question: str, top_k: int = 3, think: bool = False,
                    history=None, user_id=None, filters=None):
    """RAG 问答（一次性返回）。history 可选，多轮时传最近几轮。
    filters 可选：{"tag","date_from","date_to","source"} 元数据过滤（见 hybrid_search）。
    """
    results = hybrid_search(query=question, top_k=top_k, use_rerank=USE_RERANK,
                            user_id=user_id, filters=filters)

    if not results:
        return {
            "question": question,
            "answer": NO_RESULT_ANSWER,
            "sources": [],
            "citations": [],
        }

    answer = chat_with_llm(_build_prompt(question, results, history), think=think)

    return {
        "question": question,
        "answer": answer,
        "sources": results,
        "citations": parse_citations(answer, results),
    }


def answer_question_stream(question: str, top_k: int = 3, think: bool = False,
                           history=None, user_id=None, filters=None):
    """流式版本，yield 事件字典：

    {"type": "sources", "sources": [...]}   先告诉前端引用了哪些片段（每项带 n=1..）
    {"type": "token",   "text": "..."}      一段一段的回答文字
    {"type": "citations", "citations": [...]} 回答里用到 [n] → 对应的来源
    {"type": "done"}                        结束
    """
    results = hybrid_search(query=question, top_k=top_k, use_rerank=USE_RERANK,
                            user_id=user_id, filters=filters)

    # 先把来源推给前端，用户能立刻看到"引用了哪几条"；每项带编号 n 方便 [n] 对得上
    numbered = [dict(r, n=i + 1) for i, r in enumerate(results)]
    yield {"type": "sources", "sources": numbered}

    if not results:
        yield {"type": "token", "text": NO_RESULT_ANSWER}
        yield {"type": "done"}
        return

    pieces = []
    for piece in chat_with_llm_stream(_build_prompt(question, results, history), think=think):
        pieces.append(piece)
        yield {"type": "token", "text": piece}

    citations = parse_citations("".join(pieces), results)
    if citations:
        yield {"type": "citations", "citations": citations}

    yield {"type": "done"}


# 单独运行这个文件的时候，执行测试
if __name__ == "__main__":
    result = answer_question("什么是 RAG？")

    print("\n用户问题：")
    print(result["question"])

    print("\nAI 回答：")
    print(result["answer"])

    print("\n引用的知识片段：")
    for source in result["sources"]:
        print(source["content"])
        print("相似度：", source["score"])
        print("-" * 50)
