"""RAG 问答：检索 -> 组装上下文 -> 调模型。

提供两个入口：
- answer_question()        一次性返回完整回答（老接口用）
- answer_question_stream() 流式返回事件：先给引用来源，再逐字吐回答
"""

# 导入检索函数：从向量库找出和问题相似的文本块
from backend.retryeval import search_similar_chunks
# 导入调用大模型的函数（普通 + 流式）
from backend.llm import chat_with_llm, chat_with_llm_stream


PROMPT_TEMPLATE = """你是一个个人知识库 AI 助手。

请严格根据下面提供的知识库资料回答用户问题。

要求：
1. 优先依据知识库资料回答。
2. 不要编造资料中没有的信息。
3. 如果资料不足以回答，请明确说明知识库信息不足。
4. 使用清晰、自然的中文回答。

【知识库资料】
{context}

【用户问题】
{question}

请开始回答：
"""

NO_RESULT_ANSWER = "知识库中暂时没有找到相关内容。"


def _build_context(results):
    """把检索出来的多条文本拼成一段上下文。"""
    return "\n\n".join(
        [
            # 给每一条片段加上编号
            f"资料片段 {index + 1}：\n{item['content']}"
            for index, item in enumerate(results)
        ]
    )


def _build_prompt(question, results):
    return PROMPT_TEMPLATE.format(
        context=_build_context(results),
        question=question,
    )


def answer_question(question: str, top_k: int = 3, think: bool = False):
    """
    RAG 问答：
    1. 检索知识库
    2. 组装上下文
    3. 调用大模型回答

    think=False：关掉 qwen3 的思考模式，否则首字要等 8 秒。
    """
    results = search_similar_chunks(query=question, top_k=top_k)

    if not results:
        return {
            "question": question,
            "answer": NO_RESULT_ANSWER,
            "sources": []
        }

    answer = chat_with_llm(_build_prompt(question, results), think=think)

    return {
        "question": question,
        "answer": answer,
        "sources": results
    }


def answer_question_stream(question: str, top_k: int = 3, think: bool = False):
    """流式版本，yield 事件字典：

    {"type": "sources", "sources": [...]}   先告诉前端引用了哪些片段
    {"type": "token",   "text": "..."}      一段一段的回答文字
    {"type": "done"}                        结束
    """
    results = search_similar_chunks(query=question, top_k=top_k)

    # 先把来源推给前端，用户能立刻看到"引用了哪几条"
    yield {"type": "sources", "sources": results}

    if not results:
        yield {"type": "token", "text": NO_RESULT_ANSWER}
        yield {"type": "done"}
        return

    for piece in chat_with_llm_stream(_build_prompt(question, results), think=think):
        yield {"type": "token", "text": piece}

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
