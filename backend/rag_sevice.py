# 导入检索函数：从向量库找出和问题相似的文本块
from backend.retryeval import search_similar_chunks
# 导入调用大模型的函数（就是刚才 Ollama 那段）
from backend.llm import chat_with_llm


def answer_question(question: str, top_k: int = 3):
    """
    RAG 问答：
    1. 检索知识库
    2. 组装上下文
    3. 调用大模型回答
    """
    # 第一步：检索向量库，拿到最相关的 top_k 条片段（默认 3 条）
    results = search_similar_chunks(
        query=question,   # 用户提问
        top_k=top_k       # 返回相似度最高几条
    )

    # 如果一条相关片段都没搜到
    if not results:
        return {
            "question": question,
            "answer": "知识库中暂时没有找到相关内容。",
            "sources": []
        }

    # 第二步：把检索出来的多条文本拼成一段上下文
    context = "\n\n".join(
        [
            # 给每一条片段加上编号
            f"资料片段 {index + 1}：\n{item['content']}"
            for index, item in enumerate(results)
        ]
    )

    # 第三步：构造提示词，约束大模型，不能瞎编，只能用给的资料
    prompt = f"""
你是一个个人知识库 AI 助手。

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

    # 第四步：发给 Ollama 大模型，拿到回答
    answer = chat_with_llm(prompt)

    # 返回结构化结果：问题 + 回答 + 引用来源片段
    return {
        "question": question,
        "answer": answer,
        "sources": results
    }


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
