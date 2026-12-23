"""MCP Server（stdio）：把知识库的 search_kb / ask_kb 暴露给外部 AI 客户端。

用法：
    python -m backend.mcp_server            # stdio 传输（Claude 桌面版 / IDE / MCP 客户端）
    python -m backend.mcp_server --http     # streamable-http（默认 :8765；需设 MKAI_MCP_HTTP_TOKEN 做 Bearer 鉴权）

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
- kb_stats() → 知识库规模（文档数 / 片段数）
- list_documents(query="", limit=20, offset=0, space_id=None) → 列出知识库文档（可按标题/文件名/摘要过滤与知识空间筛选）
- get_document(document_id, max_chars=8000) → 读取单篇文档详情（正文可截断）

资源（Resources）：
- kb://documents → 知识库文档列表（id / 标题 / 来源 / 状态 / 片段数）
- kb://documents/{doc_id} → 单篇文档正文（截断到 8000 字）与摘要

提示词（Prompts）：
- ask_kb(question, top_k=3) → 让外部客户端先检索知识库再带引用回答
- explain_document(document_id, level=beginner) → 基于指定文档做分级讲解

注意：这是 MCP Server 侧（对外提供知识库），不是 mcp_client.py（Agent 用外部工具）。
"""

import json
import os
import sys
import time

from mcp.server import MCPServer

mcp = MCPServer("myknowledgeai", version="0.1.0")

# MCP Server 对外视角的 user_id 缓存（多用户数据检测结果，60 秒 TTL）
_mcp_uid_cache = {"value": None, "ts": 0.0}


def _ensure_backend_path():
    """直接 python -m backend.mcp_server 时 cwd 可能不对 → 把项目根加入 sys.path。"""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


def _mcp_user_id():
    """MCP Server 对外提供知识库的 user_id 视角。

    - 设了 MKAI_MCP_USER_ID → 用它（0 = 本地默认用户）
    - 没设 → 检测库里是否有多个 user_id 的文档：
        有多个 → 返回 None（要求显式配置，防止多用户数据泄露）
        只有 0 或无文档 → 返回 0（单机/未开鉴权，兼容原有行为）
    """
    raw = os.environ.get("MKAI_MCP_USER_ID", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            return None
    now = time.time()
    if now - _mcp_uid_cache["ts"] < 60:
        return _mcp_uid_cache["value"]
    _ensure_backend_path()
    from backend.database import get_connection
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(DISTINCT user_id) AS c FROM documents").fetchone()
        distinct = int(row["c"] or 0) if row else 0
    finally:
        conn.close()
    value = None if distinct > 1 else 0
    _mcp_uid_cache["value"] = value
    _mcp_uid_cache["ts"] = now
    return value


def _require_uid():
    """取 MCP 对外视角 user_id；多用户数据未配置时返回 (None, error_json)。"""
    uid = _mcp_user_id()
    if uid is None:
        return None, json.dumps(
            {"error": "知识库含多用户数据，请设置 MKAI_MCP_USER_ID 指定对外视角用户"
                      "（0=本地默认用户）"},
            ensure_ascii=False)
    return uid, None


def _search_kb_impl(query, top_k=5, space_id=None):
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    from backend import app_settings
    from backend.hybrid_search import hybrid_search
    try:
        if space_id is not None:
            results = hybrid_search(
                query=query, top_k=top_k, use_rerank=app_settings.use_rerank(),
                filters={"space_id": str(space_id)}, user_id=uid,
            )
        else:
            results = hybrid_search(
                query=query, top_k=top_k, use_rerank=app_settings.use_rerank(),
                user_id=uid,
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
def search_kb(query: str, top_k: int = 5, space_id: int | None = None) -> str:
    """在 MyKnowledgeAI 知识库中检索相关片段（混合检索：向量 + 关键词 + 重排）。

    参数 query：要检索的问题或关键词
    参数 top_k：返回几条，默认 5
    参数 space_id：可选，只在指定知识空间检索（0 = 未分组，不传 = 全部）
    返回：JSON 字符串，包含片段内容、来源文档、相似度分数
    """
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("tool", "search_kb", _search_kb_impl,
                             query=query, top_k=top_k, space_id=space_id)


def _ask_kb_impl(question, top_k=3, space_id=None):
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    from backend.rag_sevice import answer_question
    try:
        if space_id is not None:
            result = answer_question(question, top_k=top_k,
                                     filters={"space_id": str(space_id)},
                                     user_id=uid)
        else:
            result = answer_question(question, top_k=top_k, user_id=uid)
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
def ask_kb(question: str, top_k: int = 3, space_id: int | None = None) -> str:
    """向 MyKnowledgeAI 知识库提问（RAG：检索 + 大模型生成答案 + 引用来源）。

    参数 question：你的问题
    参数 top_k：参考片段数，默认 3
    参数 space_id：可选，只在指定知识空间回答（0 = 未分组，不传 = 全部）
    返回：JSON 字符串，包含 answer 和 sources
    """
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("tool", "ask_kb", _ask_kb_impl,
                             question=question, top_k=top_k, space_id=space_id)


def _kb_stats_impl():
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    from backend.database import get_connection
    conn = get_connection()
    try:
        docs = conn.execute(
            "SELECT COUNT(*) FROM documents WHERE user_id = ?", (uid,)).fetchone()[0]
        chunks = conn.execute(
            "SELECT COUNT(*) FROM chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE d.user_id = ?", (uid,)).fetchone()[0]
    finally:
        conn.close()
    return json.dumps({"documents": docs, "chunks": chunks}, ensure_ascii=False)


@mcp.tool()
def kb_stats() -> str:
    """查看 MyKnowledgeAI 知识库的规模：文档数、片段数。"""
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("tool", "kb_stats", _kb_stats_impl)


def _list_documents_impl(query="", limit=20, offset=0, space_id=None):
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    try:
        limit_i = int(limit)
    except (TypeError, ValueError):
        return json.dumps({"error": "limit 必须是 1-100 的整数"}, ensure_ascii=False)
    if limit_i < 1 or limit_i > 100:
        return json.dumps({"error": "limit 必须是 1-100 的整数"}, ensure_ascii=False)
    try:
        offset_i = int(offset)
    except (TypeError, ValueError):
        return json.dumps({"error": "offset 必须是非负整数"}, ensure_ascii=False)
    if offset_i < 0:
        return json.dumps({"error": "offset 必须是非负整数"}, ensure_ascii=False)
    if isinstance(query, str):
        query_s = query.strip()[:200]
    elif query is None:
        query_s = ""
    else:
        return json.dumps({"error": "query 必须是字符串"}, ensure_ascii=False)

    space_i = None
    if space_id is not None:
        try:
            space_i = int(space_id)
        except (TypeError, ValueError):
            return json.dumps({"error": "space_id 必须是非负整数"}, ensure_ascii=False)
        if space_i < 0:
            return json.dumps({"error": "space_id 必须是非负整数"}, ensure_ascii=False)

    where = ["d.user_id = ?"]
    params = [uid]
    if query_s:
        like = f"%{query_s}%"
        where.append(
            "(COALESCE(d.title, '') LIKE ? OR COALESCE(d.filename, '') LIKE ? "
            "OR COALESCE(d.summary, '') LIKE ?)"
        )
        params.extend([like, like, like])
    if space_i is not None:
        where.append("COALESCE(d.space_id, 0) = ?")
        params.append(space_i)
    where_sql = " AND ".join(where)

    from backend.database import get_connection
    conn = get_connection()
    try:
        total = conn.execute(
            f"SELECT COUNT(*) FROM documents d WHERE {where_sql}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT d.id, d.title, d.filename, d.source_url, d.status, d.summary,
                   d.space_id, d.created_at,
                   (SELECT COUNT(*) FROM chunks c WHERE c.document_id = d.id) AS chunk_count
            FROM documents d
            WHERE {where_sql}
            ORDER BY d.id DESC
            LIMIT ? OFFSET ?
            """,
            params + [limit_i, offset_i],
        ).fetchall()
    finally:
        conn.close()
    docs = [
        {
            "id": row["id"],
            "title": row["title"] or row["filename"] or f"文档 #{row['id']}",
            "filename": row["filename"] or "",
            "source_url": row["source_url"] or "",
            "status": row["status"] or "",
            "summary": (row["summary"] or "")[:300],
            "space_id": int(row["space_id"] or 0),
            "chunk_count": row["chunk_count"],
            "created_at": str(row["created_at"] or ""),
        }
        for row in rows
    ]
    return json.dumps(
        {
            "query": query_s,
            "limit": limit_i,
            "offset": offset_i,
            "total": total,
            "count": len(docs),
            "documents": docs,
        },
        ensure_ascii=False,
    )


@mcp.tool()
def list_documents(query: str = "", limit: int = 20, offset: int = 0,
                   space_id: int | None = None) -> str:
    """列出 MyKnowledgeAI 知识库中的文档（新的在前，可按关键词/知识空间过滤）。

    参数 query：可选关键词（匹配标题、文件名、摘要）
    参数 limit：返回几条，1-100，默认 20
    参数 offset：跳过前几条，默认 0
    参数 space_id：可选，只看指定知识空间（0 = 未分组，不传 = 全部）
    返回：JSON 字符串，包含 total / count / documents（id、标题、来源、状态、摘要、片段数）
    """
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("tool", "list_documents", _list_documents_impl,
                             query=query, limit=limit, offset=offset, space_id=space_id)


def _get_document_impl(document_id, max_chars=8000):
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    raw = "" if document_id is None else str(document_id).strip()
    try:
        doc_id = int(raw)
    except (TypeError, ValueError):
        return json.dumps({"error": "document_id 必须是正整数"}, ensure_ascii=False)
    if doc_id <= 0:
        return json.dumps({"error": "document_id 必须是正整数"}, ensure_ascii=False)
    try:
        max_i = int(max_chars)
    except (TypeError, ValueError):
        return json.dumps({"error": "max_chars 必须是 100-20000 的整数"}, ensure_ascii=False)
    if max_i < 100 or max_i > 20000:
        return json.dumps({"error": "max_chars 必须是 100-20000 的整数"}, ensure_ascii=False)

    from backend.database import get_connection
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, title, filename, source_url, status, summary, content, "
            "space_id, created_at FROM documents WHERE id = ? AND user_id = ?",
            (doc_id, uid),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return json.dumps({"error": f"文档 {doc_id} 不存在"}, ensure_ascii=False)
    content = row["content"] or ""
    return json.dumps(
        {
            "id": row["id"],
            "title": row["title"] or row["filename"] or f"文档 #{row['id']}",
            "filename": row["filename"] or "",
            "source_url": row["source_url"] or "",
            "status": row["status"] or "",
            "summary": row["summary"] or "",
            "space_id": int(row["space_id"] or 0),
            "created_at": str(row["created_at"] or ""),
            "content": content[:max_i],
            "content_length": len(content),
            "truncated": len(content) > max_i,
        },
        ensure_ascii=False,
    )


@mcp.tool()
def get_document(document_id: str, max_chars: int = 8000) -> str:
    """读取 MyKnowledgeAI 知识库中单篇文档的详情。

    参数 document_id：文档 id（正整数）
    参数 max_chars：正文最多返回多少字，100-20000，默认 8000
    返回：JSON 字符串，包含标题、来源、状态、摘要、正文（可能截断标记 truncated）
    """
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("tool", "get_document", _get_document_impl,
                             document_id=document_id, max_chars=max_chars)


def _documents_impl():
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    from backend.database import get_connection
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT d.id, d.title, d.filename, d.source_url, d.status, d.summary,
                   d.created_at,
                   (SELECT COUNT(*) FROM chunks c WHERE c.document_id = d.id) AS chunk_count
            FROM documents d
            WHERE d.user_id = ?
            ORDER BY d.id DESC
            LIMIT 200
            """
        , (uid,)).fetchall()
    finally:
        conn.close()
    docs = [
        {
            "id": row["id"],
            "title": row["title"] or row["filename"] or f"文档 #{row['id']}",
            "source_url": row["source_url"] or "",
            "status": row["status"] or "",
            "summary": (row["summary"] or "")[:300],
            "chunk_count": row["chunk_count"],
        }
        for row in rows
    ]
    return json.dumps({"count": len(docs), "documents": docs}, ensure_ascii=False)


@mcp.resource("kb://documents", name="documents", mime_type="application/json",
              description="MyKnowledgeAI 知识库文档列表（最多 200 篇：id / 标题 / 来源 / 状态 / 片段数）")
def documents_resource() -> str:
    """列出知识库里的文档（新的在前）。"""
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("resource", "kb://documents", _documents_impl)


def _document_impl(doc_id):
    _ensure_backend_path()
    uid, err = _require_uid()
    if err:
        return err
    from backend.database import get_connection
    try:
        document_id = int(str(doc_id).strip())
    except (TypeError, ValueError):
        return json.dumps({"error": "doc_id 必须是整数"}, ensure_ascii=False)
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, title, filename, source_url, status, summary, content, created_at "
            "FROM documents WHERE id = ? AND user_id = ?",
            (document_id, uid),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return json.dumps({"error": f"文档 {document_id} 不存在"}, ensure_ascii=False)
    content = row["content"] or ""
    return json.dumps(
        {
            "id": row["id"],
            "title": row["title"] or row["filename"] or f"文档 #{row['id']}",
            "source_url": row["source_url"] or "",
            "status": row["status"] or "",
            "summary": row["summary"] or "",
            "created_at": str(row["created_at"] or ""),
            "content": content[:8000],
            "truncated": len(content) > 8000,
        },
        ensure_ascii=False,
    )


@mcp.resource("kb://documents/{doc_id}", name="document", mime_type="application/json",
              description="读取知识库单篇文档：标题 / 摘要 / 正文（截断到 8000 字）/ 原始链接")
def document_resource(doc_id: str) -> str:
    """读取单篇文档正文。"""
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("resource", "kb://documents/{doc_id}", _document_impl,
                             doc_id=doc_id)


def _ask_kb_prompt_impl(question, top_k="3"):
    try:
        k = max(1, min(int(top_k), 10))
    except (TypeError, ValueError):
        k = 3
    return (
        "请使用 MyKnowledgeAI 提供的 MCP 工具回答下面的问题。\n\n"
        f"问题：{question}\n\n"
        "要求：\n"
        f"1. 先调用 search_kb（或 ask_kb，top_k={k}）检索本地知识库；\n"
        "2. 回答只依据检索到的资料，并标注来源文档标题；\n"
        "3. 知识库里没有相关内容时明确说明，不要用通用知识编造具体细节。"
    )


@mcp.prompt(name="ask_kb", description="让外部 AI 客户端先检索 MyKnowledgeAI 知识库，再基于资料带引用回答")
def ask_kb_prompt(question: str, top_k: str = "3") -> str:
    """生成一个 RAG 问答提示词。"""
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("prompt", "ask_kb", _ask_kb_prompt_impl,
                             question=question, top_k=top_k)


def _explain_document_prompt_impl(document_id, level="beginner"):
    level_text = str(level or "beginner").strip()[:20] or "beginner"
    return (
        f"请阅读 MyKnowledgeAI 知识库中的文档 {document_id}，并做一段 {level_text} 难度的中文讲解。\n"
        "步骤：\n"
        f"1. 调用资源 kb://documents/{document_id} 读取文档内容；\n"
        "2. 先说明文档解决什么问题，再分点讲清核心概念与关键步骤；\n"
        "3. 讲解只依据文档内容，不确定的地方明确说明。"
    )


@mcp.prompt(name="explain_document", description="让外部 AI 客户端基于知识库中某篇文档做分级讲解")
def explain_document_prompt(document_id: str, level: str = "beginner") -> str:
    """生成基于指定文档的讲解提示词。"""
    _ensure_backend_path()
    from backend import mcp_audit
    return mcp_audit.audited("prompt", "explain_document", _explain_document_prompt_impl,
                             document_id=document_id, level=level)


def _bearer_guard(asgi_app, token):
    """--http 模式的 ASGI 包装：要求 Authorization: Bearer <token>，否则 401。"""
    body = b'{"error":"unauthorized"}'

    async def app(scope, receive, send):
        if scope.get("type") == "http":
            headers = {k.lower(): v for k, v in (scope.get("headers") or [])}
            auth = (headers.get(b"authorization") or b"").decode("latin-1")
            if auth != "Bearer " + token:
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"),
                                        (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await asgi_app(scope, receive, send)

    return app


def main():
    if "--http" in sys.argv:
        token = os.environ.get("MKAI_MCP_HTTP_TOKEN", "").strip()
        if not token:
            print("--http 模式需要设置 MKAI_MCP_HTTP_TOKEN（Bearer 鉴权）；未设置拒绝启动")
            raise SystemExit(2)
        port = 8765
        for i, a in enumerate(sys.argv):
            if a == "--port" and i + 1 < len(sys.argv):
                try:
                    port = int(sys.argv[i + 1])
                except ValueError:
                    pass
        import uvicorn
        app = mcp.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1")
        uvicorn.run(_bearer_guard(app, token), host="127.0.0.1", port=port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
