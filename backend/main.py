# 导入FastAPI核心组件、文件上传、异常类
from fastapi import FastAPI, UploadFile, File, HTTPException
# Path 用于跨平台文件路径处理
from pathlib import Path
# 导入数据库连接、初始化函数
from backend.database import get_connection, init_db
from backend.chunk_service import save_document_chunks
from backend.retryeval import search_similar_chunks
from backend.rag_sevice import answer_question
# 创建FastAPI应用实例
app = FastAPI(
    title="MyKnowledgeAI",
    description="个人 AI 知识中枢",
    version="0.1.0"
)

# 定义上传文件存放目录
BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "data" / "uploads"
# 目录不存在就创建，多层目录也会自动生成
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


# 服务启动事件：启动时自动初始化数据库建表
@app.on_event("startup")
def startup():
    init_db()


# 根路径测试接口
@app.get("/")
def home():
    return {
        "message": "MyKnowledgeAI 后端启动成功！"
    }


# 健康检查接口
@app.get("/health")
def health():
    return {"status": "ok"}


# 文档上传接口 POST
@app.post("/documents/upload")
async def upload_document(file: UploadFile = File(...)):

    # 只允许 TXT 文件
    if not file.filename or Path(file.filename).suffix.lower() != ".txt":
        raise HTTPException(
            status_code=400,
            detail="目前只支持 TXT 文件"
        )

    # 读取上传文件
    content_bytes = await file.read()
    # 输出文件信息
    print("上传文件名：", file.filename)
    print("文件字节数：", len(content_bytes))
    print("文件前100字节：", repr(content_bytes[:100]))
    try:
        content = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=400,
            detail="文件编码必须为 UTF-8"
        )
    # 第一步：保存原始文档
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO documents (filename, content)
            VALUES (?, ?)
            """,
            (file.filename, content)
        )
        document_id = cursor.lastrowid
    print("准备调用知识片段保存服务")
    total_chunks = save_document_chunks(
        document_id,
            content
    )
    print("知识片段保存服务执行完成")
    print("保存片段数量：", total_chunks)
    # 第三步：返回结果
    return {
        "message": "文档上传成功，自动切片完成",
        "document_id": document_id,
        "filename": file.filename,
        "total_chunks": total_chunks
    }

@app.get("/documents")
def list_documents():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, filename, created_at
            FROM documents
            ORDER BY id DESC
            """
        ).fetchall()

    return {
        "total": len(rows),
        "documents": [dict(row) for row in rows]
    }


# 获取指定文档内容
@app.get("/documents/{document_id}")
def get_document(document_id: int):
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, filename, content, created_at
            FROM documents
            WHERE id = ?
            """,
            (document_id,)
        ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="文档不存在"
        )

    return dict(row)
# 查询指定文档的所有知识片段
@app.get("/documents/{document_id}/chunks")
def list_document_chunks(document_id: int):

    with get_connection() as conn:

        # 检查文档是否存在
        document = conn.execute(
            "SELECT id, filename FROM documents WHERE id = ?",
            (document_id,)
        ).fetchone()

        if document is None:
            raise HTTPException(
                status_code=404,
                detail="文档不存在"
            )

        # 查询该文档的所有切片
        rows = conn.execute(
            """
            SELECT id, document_id, chunk_index, content, created_at
            FROM chunks
            WHERE document_id = ?
            ORDER BY chunk_index ASC
            """,
            (document_id,)
        ).fetchall()

    return {
        "document_id": document_id,
        "filename": document["filename"],
        "total_chunks": len(rows),
        "chunks": [dict(row) for row in rows]
    }
# 查询单个知识片段
@app.get("/chunks/{chunk_id}")
def get_chunk(chunk_id: int):

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, document_id, chunk_index, content, created_at
            FROM chunks
            WHERE id = ?
            """,
            (chunk_id,)
        ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="知识片段不存在"
        )

    return dict(row)
# 知识库语义检索接口
@app.get("/search")
def search_knowledge(
    query: str,
    top_k: int = 3
):
    if not query.strip():
        raise HTTPException(
            status_code=400,
            detail="搜索内容不能为空"
        )

    if top_k < 1 or top_k > 20:
        raise HTTPException(
            status_code=400,
            detail="top_k 必须在 1 到 20 之间"
        )

    results = search_similar_chunks(
        query=query,
        top_k=top_k
    )

    return {
        "query": query,
        "total": len(results),
        "results": results
    }
# 导入 FastAPI 的异常类，用来返回规范的 HTTP 错误
from fastapi import HTTPException
# Pydantic 的基础模型，用来校验请求的 JSON 数据
from pydantic import BaseModel

# 定义请求体模型：规定前端传过来的数据格式 + 自动校验
class ChatRequest(BaseModel):
    question: str   # 必须传字符串：用户提问
    top_k: int = 3  # 可选，默认值 3，返回几条检索片段

# 注册 POST 接口，地址 /chat
@app.post("/chat")
def chat(request: ChatRequest):
    # 判断：去掉首尾空格之后，如果是空字符串
    if not request.question.strip():
        # 抛出 400 错误（客户端参数错误），附带提示文字
        raise HTTPException(
            status_code=400,
            detail="问题不能为空"
        )

    # 校验 top_k 范围，防止传不合理数字
    if request.top_k < 1 or request.top_k > 20:
        raise HTTPException(
            status_code=400,
            detail="top_k 必须在 1 到 20 之间"
        )

    # 调用我们写好的 RAG 问答函数
    result = answer_question(
        question=request.question,
        top_k=request.top_k
    )

    # 直接返回结果，FastAPI 自动转为 JSON
    return result
