"""MCP Server（stdio）：把知识库的 search_kb / ask_kb 暴露给外部 AI 客户端。

用法：
    python -m backend.mcp_server            # stdio 传输（Claude 桌面版 / IDE / MCP 客户端）
    python -m backend.mcp_server --http     # streamable-http（默认 :8765）

外部客户端配置示例（Claude Desktop 的 mcpServers）：
    {
      "mcpServers": {
        "myknowledgeai": {
          "command": "D:/kafa/AIProjects/MyKnowledegeAI/.venv/Scripts/python.exe",
          "args": ["-m", "backend.mcp_server"],
          "cwd": "D:/kafa/AIProjects/MyKnowledegeAI"
        }
      }
    }

工具：
- search_kb(query, top_k=5) → 混合检索（向量+BM25+重排），返回片段列表
- ask_kb(question, top_k=3) → RAG 问答，带引用来源
- stats() → 知识库规模（文档数 / 片段数）

注意：这是 MCP Server 侧（对外提供知识库），不是 mcp_client.py（Agent 用外部工具）。
"""

import json
import sys

from mcp.server import MCPServer

mcp = MCPServer("myknowledgeai", version="0.1.0")


def _ensure_backend_path():
    """直接 python -m backend.mcp_server 时 cwd 可能不对 → 把项目根加入 sys.path。"""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


@mcp.tool()
def search_kb(query: str, top_k: int = 5) -> str:
    """在 MyKnowledgeAI 知识库中检索相关片段（混合检索：向量 + 关键词 + 重排）。

    参数 query：要检索的问题或关键词
    参数 top_k：返回几条，默认 5
    返回：JSON 字符串，包含片段内容、来源文档、相似度分数
    """
    _ensure_backend_path()
    from backend import app_settings
    from backend.hybrid_search import hybrid_search
    try:
        results = hybrid_search(
            query=query, top_k=top_k, use_rerank=app_settings.use_rerank()
        )
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
    items = []
    for r in results or []:
        items.append({
            "content": (r.get("content") or "")[:500],
            "document_id": r.get("document_id"),
            "similarity": r.get("similarity") or r.get("score"),
            "title": r.get("title") or r.get("filename") or "",
        })
    return json.dumps({"query": query, "count": len(items), "results": items},
                      ensure_ascii=False)


@mcp.tool()
def ask_kb(question: str, top_k: int = 3) -> str:
    """向 MyKnowledgeAI 知识库提问（RAG：检索 + 大模型生成答案 + 引用来源）。

    参数 question：你的问题
    参数 top_k：参考片段数，默认 3
    返回：JSON 字符串，包含 answer 和 sources
    """
    _ensure_backend_path()
    from backend.rag_sevice import answer_question
    try:
        result = answer_question(question, top_k=top_k)
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
    return json.dumps({
        "question": question,
        "answer": result.get("answer", ""),
        "sources": [
            {"content": (s.get("content") or "")[:300],
             "similarity": s.get("similarity") or s.get("score"),
             "document_id": s.get("document_id"),
             "title": s.get("title") or ""}
            for s in (result.get("sources") or [])
        ],
    }, ensure_ascii=False)


@mcp.tool()
def kb_stats() -> str:
    """查看 MyKnowledgeAI 知识库的规模：文档数、片段数。"""
    _ensure_backend_path()
    from backend.database import get_connection
    conn = get_connection()
    try:
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    finally:
        conn.close()
    return json.dumps({"documents": docs, "chunks": chunks}, ensure_ascii=False)


def main():
    if "--http" in sys.argv:
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
