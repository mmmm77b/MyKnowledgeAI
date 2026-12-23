"""知识库服务端搜索/筛选/分页（GET /documents?q=&status=&tag=&space_id=&limit=&offset=）。"""

import json

from fastapi.testclient import TestClient

from backend import spaces
from backend.database import get_connection
from backend.main import app


def _seed():
    space = spaces.create_space("检索空间", user_id=0)
    conn = get_connection()
    try:
        rows = [
            ("a.md", "这是一篇介绍检索增强生成的文章正文内容", "RAG 检索增强生成入门",
             json.dumps({"tldr": "先检索再生成", "tags": ["RAG", "检索"]}, ensure_ascii=False),
             "active", space["id"]),
            ("b.txt", "红烧肉做法与烹饪技巧正文", "普通的烹饪笔记",
             json.dumps({"tldr": "家常菜", "tags": ["生活"]}, ensure_ascii=False),
             "skipped", 0),
            ("c.md", "sqlite-vec 与 pgvector 对比正文", "向量数据库对比",
             json.dumps({"tldr": "sqlite-vec 与 pgvector", "tags": ["向量"]}, ensure_ascii=False),
             "pending", 0),
            ("d.md", "满级评测正文包含 100% 覆盖率", "100% 满级评测",
             json.dumps({"tldr": "百分号测试", "tags": ["评测"]}, ensure_ascii=False),
             "active", 0),
        ]
        for filename, content, title, summary, status, space_id in rows:
            conn.execute(
                "INSERT INTO documents "
                "(filename, content, title, summary, status, space_id, user_id) "
                "VALUES (?, ?, ?, ?, ?, ?, 0)",
                (filename, content, title, summary, status, space_id),
            )
        # 其他用户的文档不应被搜到
        conn.execute(
            "INSERT INTO documents (filename, content, title, status, user_id) "
            "VALUES ('other.md', 'RAG 别人的文档', '别人的 RAG', 'active', 99)"
        )
        conn.commit()
    finally:
        conn.close()
    return space["id"]


def test_documents_search_by_title_content_summary_and_case(test_db):
    _seed()
    with TestClient(app) as c:
        # 匹配标题
        r = c.get("/documents", params={"q": "rag"})
        assert r.status_code == 200
        titles = [d["title"] for d in r.json()["documents"]]
        assert titles == ["RAG 检索增强生成入门"]      # 忽略大小写，且不跨用户
        # 匹配正文
        r = c.get("/documents", params={"q": "红烧肉"})
        assert [d["title"] for d in r.json()["documents"]] == ["普通的烹饪笔记"]
        # 匹配摘要里的 tldr/标签
        r = c.get("/documents", params={"q": "pgvector"})
        assert [d["title"] for d in r.json()["documents"]] == ["向量数据库对比"]
        # 文件名
        r = c.get("/documents", params={"q": "c.md"})
        assert [d["title"] for d in r.json()["documents"]] == ["向量数据库对比"]
        # % 按字面量匹配（不是通配符）
        r = c.get("/documents", params={"q": "100%"})
        assert [d["title"] for d in r.json()["documents"]] == ["100% 满级评测"]
        r = c.get("/documents", params={"q": "%"})
        assert [d["title"] for d in r.json()["documents"]] == ["100% 满级评测"]


def test_documents_filter_by_status_tag_space_and_validation(test_db):
    space_id = _seed()
    with TestClient(app) as c:
        r = c.get("/documents", params={"status": "skipped"})
        assert [d["title"] for d in r.json()["documents"]] == ["普通的烹饪笔记"]
        r = c.get("/documents", params={"status": "active", "space_id": space_id})
        assert [d["title"] for d in r.json()["documents"]] == ["RAG 检索增强生成入门"]
        # 标签精确匹配（忽略大小写）
        r = c.get("/documents", params={"tag": "rag"})
        assert [d["title"] for d in r.json()["documents"]] == ["RAG 检索增强生成入门"]
        # 组合条件
        r = c.get("/documents", params={"q": "向量", "status": "pending", "tag": "向量"})
        assert [d["title"] for d in r.json()["documents"]] == ["向量数据库对比"]
        # 非法状态 400
        assert c.get("/documents", params={"status": "unknown"}).status_code == 400


def test_documents_pagination_total_and_offset(test_db):
    _seed()
    with TestClient(app) as c:
        all_docs = c.get("/documents").json()
        assert all_docs["total"] == 4 and len(all_docs["documents"]) == 4
        page1 = c.get("/documents", params={"limit": 2, "offset": 0}).json()
        assert page1["total"] == 4 and len(page1["documents"]) == 2
        assert [d["id"] for d in page1["documents"]] == [
            d["id"] for d in all_docs["documents"][:2]
        ]
        page2 = c.get("/documents", params={"limit": 2, "offset": 2}).json()
        assert page2["total"] == 4 and len(page2["documents"]) == 2
        assert [d["id"] for d in page2["documents"]] == [
            d["id"] for d in all_docs["documents"][2:]
        ]
        page3 = c.get("/documents", params={"limit": 2, "offset": 4}).json()
        assert page3["total"] == 4 and page3["documents"] == []
        # 过滤后的 total 与分页
        filtered = c.get("/documents", params={"q": "正文", "limit": 1, "offset": 1}).json()
        assert filtered["total"] == 4 and len(filtered["documents"]) == 1
        # 标签过滤后再分页
        tagged = c.get("/documents", params={"tag": "rag", "limit": 1, "offset": 0}).json()
        assert tagged["total"] == 1 and len(tagged["documents"]) == 1


def test_document_detail_includes_chunk_count(test_db):
    _seed()
    with TestClient(app) as c:
        doc_id = c.get("/documents").json()["documents"][0]["id"]
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO chunks (document_id, chunk_index, content) VALUES (?, 0, ?)",
                (doc_id, "片段内容"),
            )
            conn.commit()
        finally:
            conn.close()
        detail = c.get(f"/documents/{doc_id}").json()
        assert detail["chunk_count"] == 1
