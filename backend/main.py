# 导入FastAPI核心组件、文件上传、异常类
import json
import queue
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks, Request, Depends
from fastapi.responses import StreamingResponse, JSONResponse, Response
from pydantic import BaseModel
# Path 用于跨平台文件路径处理
from pathlib import Path
# 导入数据库连接、初始化函数
from backend.database import get_connection, init_db
from backend.chunk_service import save_document_chunks
from backend.hybrid_search import hybrid_search
from backend.rag_sevice import answer_question, answer_question_stream
from backend import hotspot
from backend import scheduler
from backend import sources_config
from backend import session_store
from backend import spaces
from backend.logging_utils import get_logger
from fastapi.middleware.cors import CORSMiddleware

log = get_logger("main")
import time as _time
_START_TIME = _time.time()

# 创建FastAPI应用实例
app = FastAPI(
    title="MyKnowledgeAI",
    description="个人 AI 知识中枢",
    version="0.1.0"
)
origins = [
    "http://127.0.0.1:5500",
    "http://localhost:5500"
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,      # 只允许这两个地址跨域（一般是 VSCode Live Server 前端）
    # Electron 桌面端 / 本地任意端口的前端页面也放行（本机回环地址）
    allow_origin_regex=r"http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_credentials=True,     # 允许本地回环来源带 Cookie（HttpOnly token Cookie 鉴权）
    allow_methods=["*"],        # 允许全部请求方法：GET、POST 等
    allow_headers=["*"],        # 允许全部请求头
)

from backend import ratelimit
from backend import metrics as _metrics


def _metric_path(request: Request) -> str:
    """指标里的 path：优先用路由模板（/documents/{document_id}），否则原路径。"""
    route = request.scope.get("route")
    if route is not None and getattr(route, "path", None):
        return route.path
    return request.url.path


def _client_ip(request: Request) -> str:
    """限流用的 client 标识：只有本机/受信反代才采信 X-Forwarded-For。

    - 默认只信任本机回环（127.0.0.1 / ::1）来的 XFF（本机反代）
    - docker nginx 反代：在 compose 设 MKAI_TRUSTED_PROXIES="*" 或逗号分隔白名单
    - 不信任时用 request.client.host（防伪造 XFF 绕过限流）
    """
    import os
    host = request.client.host if request.client else "local"
    trusted = (os.environ.get("MKAI_TRUSTED_PROXIES") or "").strip()
    if trusted == "*":
        trust = True
    elif trusted:
        trust = host in {p.strip() for p in trusted.split(",") if p.strip()}
    else:
        trust = host in ("127.0.0.1", "::1")
    if trust:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()
    return host


# 请求上下文中间件：请求 ID + 限流 + 指标。
# 每个响应都带 X-Request-ID（也可从请求头传进来，方便链路追踪）
@app.middleware("http")
async def request_context(request: Request, call_next):
    import time as _time
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    request.state.request_id = request_id

    # 限流（MKAI_RATE_LIMIT=0 可关；默认 120 次/分钟/IP）
    client = _client_ip(request)
    allowed, retry_after = ratelimit.check(client)
    if not allowed:
        _metrics.record(_metric_path(request), 429, 0.0)
        return JSONResponse(
            status_code=429,
            content={"detail": "请求太频繁，请稍后再试", "request_id": request_id},
            headers={"Retry-After": str(retry_after), "X-Request-ID": request_id},
        )

    _metrics.inc_inflight()
    t0 = _time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        _metrics.dec_inflight()
        _metrics.record(_metric_path(request), 500, _time.perf_counter() - t0)
        raise
    _metrics.dec_inflight()
    _metrics.record(_metric_path(request), response.status_code, _time.perf_counter() - t0)
    response.headers["X-Request-ID"] = request_id
    return response


def _rid(request):
    """从 request.state 拿请求 ID（异常处理里用）。"""
    return getattr(request.state, "request_id", "")


def _internal_error_text(message: str, exc: Exception, request: Request | None = None) -> str:
    """内部异常统一文案：完整异常只写日志，对外只给通用文案 + request_id。

    不把 type(exc)/str(exc) 拼进对外文本（可能泄露文件路径、SQL、上游地址等），
    排查时用 request_id 在日志里查完整异常。HTTP detail 与 SSE error 事件共用。
    """
    rid = _rid(request) if request is not None else ""
    log.error("%s request_id=%s: %s: %s", message, rid, type(exc).__name__, exc)
    suffix = f"（request_id={rid}）" if rid else ""
    return f"{message}，请查看服务日志{suffix}"


def _internal_error(message: str, exc: Exception, request: Request | None = None,
                    status_code: int = 500) -> HTTPException:
    """内部异常统一出口：HTTP detail 只回通用文案 + request_id。"""
    return HTTPException(status_code=status_code,
                         detail=_internal_error_text(message, exc, request))


def _uid(request) -> int:
    """当前请求的 user_id（多用户数据隔离）。

    - 开了 MKAI_AUTH 且登录了 → token payload 的 sub（用户 id）
    - 没开鉴权 / 未登录 → 0（本地默认用户；单机模式下所有数据都属于它）
    """
    user = getattr(request.state, "user", None)
    if user:
        try:
            return int(user.get("sub") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def require_admin(request: Request):
    """管理接口依赖：没开鉴权（本地单机）视作管理员；开了则要求 users.is_admin。

    用在 /db/*、/settings PUT、/llm/config PUT、/sources 写操作、/scheduler 写操作上，
    防止多用户模式下普通用户越权改配置、恢复数据库或改采集源。
    """
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")


# 统一异常处理：所有错误返回同一形状 {detail, request_id}
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "request_id": _rid(request)},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    log.error("未处理异常 request_id=%s: %s: %s", _rid(request), type(exc).__name__, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "服务器内部错误", "request_id": _rid(request)},
    )


from fastapi.exceptions import RequestValidationError


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors(), "request_id": _rid(request)},
    )


# ---------------------------------------------------------------- 认证（可选）
# 环境变量 MKAI_AUTH=1 才开；默认 0 = 单机不鉴权（保持现状）。
from backend import auth

# 不需要 token 的路径（开鉴权时仍放行）
_AUTH_FREE_PATHS = {
    "/", "/health",
    "/auth/login", "/auth/register", "/auth/status",
    "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect",
}

# 鉴权 cookie 名：登录成功由后端 Set-Cookie（HttpOnly，JS 读不到，防 XSS 窃取）
AUTH_COOKIE_NAME = "mkai_token"
_LOCAL_ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$")


def _auth_error_response(request: Request, rid: str) -> JSONResponse:
    """鉴权中间件在 CORS 外层返回 401 时手动补齐 CORS 头。

    否则浏览器只会看到 "Failed to fetch"，前端无法区分未登录与后端不可达。
    """
    headers = {"X-Request-ID": rid}
    origin = request.headers.get("origin")
    if origin and (origin in origins or _LOCAL_ORIGIN_RE.match(origin)):
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Credentials"] = "true"
        headers["Vary"] = "Origin"
    return JSONResponse(
        status_code=401,
        content={"detail": "未登录或登录已过期", "request_id": rid},
        headers=headers,
    )


def _bearer_token(request: Request):
    """拿 token：Authorization: Bearer 头 优先，其次 HttpOnly Cookie。

    不再支持 ?token= 查询参数：token 出现在 URL 里会进浏览器历史、
    nginx access log 和 Referer，是明确的泄露面。
    """
    h = request.headers.get("Authorization") or ""
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.cookies.get(AUTH_COOKIE_NAME) or ""


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    if not auth.auth_enabled() or request.method == "OPTIONS":
        return await call_next(request)
    path = request.url.path
    if path in _AUTH_FREE_PATHS:
        return await call_next(request)

    token = _bearer_token(request)
    payload = auth.decode_token(token) if token else None
    if payload and auth.is_token_revoked(payload):
        payload = None
    if not payload:
        rid = _rid(request) or uuid.uuid4().hex[:12]
        # 这个中间件比 request_context 外面一圈，request.state.request_id 可能还没设
        try:
            request.state.request_id = rid
        except Exception:
            pass
        return _auth_error_response(request, rid)
    request.state.user = payload
    return await call_next(request)


class AuthRequest(BaseModel):
    username: str
    password: str


@app.post("/auth/register")
def auth_register(payload: AuthRequest, response: Response):
    """注册新用户（用户名 3-32 位，密码至少 8 位 + 拒绝常见弱口令）。

    设置 MKAI_ALLOW_REGISTER=0 关闭公开注册（多用户/公网暴露时建议关闭，
    首个管理员可先注册后关闭，或用 /auth/users 由管理员建号）。
    """
    import os as _os
    allow = (_os.environ.get("MKAI_ALLOW_REGISTER") or "1").strip().lower()
    if allow in ("0", "false", "no", "off"):
        raise HTTPException(status_code=403, detail="注册已关闭，请联系管理员创建账号")
    response.headers["Cache-Control"] = "no-store"

    username = (payload.username or "").strip()
    password = payload.password or ""
    if not (3 <= len(username) <= 32):
        raise HTTPException(status_code=400, detail="用户名需 3-32 个字符")
    from backend import auth as _auth
    pw_ok, pw_reason = _auth.validate_password_strength(password)
    if not pw_ok:
        raise HTTPException(status_code=400, detail=pw_reason)

    existing = _auth.get_user_by_username(username)
    if existing:
        raise HTTPException(status_code=409, detail="用户名已存在")
    uid = _auth.create_user(username, password)
    if uid is None:
        raise HTTPException(status_code=409, detail="用户名已存在")
    # 第一个注册的人 = 管理员
    if _auth.count_users() == 1:
        conn = get_connection()
        try:
            conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (uid,))
            conn.commit()
        finally:
            conn.close()
    return {"id": uid, "username": username}


@app.post("/auth/login")
def auth_login(payload: AuthRequest, response: Response):
    """登录 → 返回 bearer token。失败限流：同一用户名 5 次错误锁 10 分钟。"""
    from backend import auth as _auth
    from backend import login_guard

    username = (payload.username or "").strip()
    if not username:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    response.headers["Cache-Control"] = "no-store"

    if not login_guard.can_attempt(username):
        remain = login_guard.remaining_lock(username)
        minutes = max(1, (remain + 59) // 60) if remain else 10
        raise HTTPException(
            status_code=429,
            detail=f"登录尝试次数过多，请 {minutes} 分钟后再试",
            headers={"Retry-After": str(max(1, remain))},
        )

    user = _auth.get_user_by_username(username)
    if not user or not _auth.verify_password(payload.password or "",
                                             user["password_hash"]):
        login_guard.record_fail(username)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user.get("disabled"):
        raise HTTPException(status_code=403, detail="账号已被禁用")
    login_guard.clear(username)
    if _auth.needs_rehash(user["password_hash"]):
        _auth.update_password(user["id"], payload.password)   # 老 PBKDF2 登录后升级 Argon2
    token = _auth.create_token(user["id"], user["username"])
    # HttpOnly Cookie 持有 token（JS 读不到，防 XSS）；响应仍带 token 供 CLI/测试用
    response.set_cookie(AUTH_COOKIE_NAME, token,
                        max_age=_auth.TOKEN_TTL_SECONDS,
                        httponly=True, samesite="lax", path="/")
    return {"token": token, "username": user["username"], "user_id": user["id"]}


@app.get("/auth/me")
def auth_me(request: Request):
    """当前登录用户（没开鉴权时返回 auth_enabled:false）。"""
    from backend import auth as _auth
    if not _auth.auth_enabled():
        return {"auth_enabled": False, "user": None}
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="未登录")
    uid = user.get("sub")
    conn = get_connection()
    try:
        row = conn.execute("SELECT is_admin FROM users WHERE id = ?", (uid,)).fetchone()
    finally:
        conn.close()
    return {"auth_enabled": True,
            "user": {"id": uid, "username": user.get("username"),
                     "is_admin": bool(row and row["is_admin"])}}


@app.get("/auth/status")
def auth_status():
    """是否开启了鉴权 + 有没有用户（前端判断要不要显示登录页）。"""
    from backend import auth as _auth
    return {"auth_enabled": _auth.auth_enabled(),
            "user_count": _auth.count_users()}


class ChangePasswordIn(BaseModel):
    old_password: str = ""
    new_password: str = ""


@app.post("/auth/password")
def change_password(payload: ChangePasswordIn, request: Request, response: Response):
    """当前登录用户改密码（鉴权关闭时不可用）；改完旧 token 全部失效并清掉 Cookie。"""
    from backend import auth as _auth
    if not _auth.auth_enabled():
        raise HTTPException(status_code=400, detail="未开启鉴权（MKAI_AUTH=1 才支持改密码）")
    user = getattr(request.state, "user", None) or {}
    uid = user.get("sub")
    if not uid:
        raise HTTPException(status_code=401, detail="未登录")
    pw_ok, pw_reason = _auth.validate_password_strength(payload.new_password)
    if not pw_ok:
        raise HTTPException(status_code=400, detail=pw_reason)
    row = _auth.get_user(uid)
    if not row or not _auth.verify_password(payload.old_password, row["password_hash"]):
        raise HTTPException(status_code=400, detail="旧密码不对")
    _auth.update_password(uid, payload.new_password)
    _auth.bump_token_version(uid)   # 旧 token 全部失效
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return {"ok": True, "relogin_required": True}


@app.post("/auth/logout")
def auth_logout(request: Request, response: Response):
    """登出：递增 token_version，让当前 token 立即失效，并清掉 HttpOnly Cookie。"""
    from backend import auth as _auth
    user = getattr(request.state, "user", None) or {}
    uid = user.get("sub")
    if uid is not None:
        _auth.bump_token_version(uid)
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return {"ok": True}


# 定义上传文件存放目录
BASE_DIR = Path(__file__).resolve().parent.parent
from backend.database import DATA_DIR as _DATA_DIR
UPLOAD_DIR = _DATA_DIR / "uploads"
# 目录不存在就创建，多层目录也会自动生成
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


# 服务启动事件：初始化数据库 + 启动定时抓取
@app.on_event("startup")
async def startup():
    init_db()
    try:
        from backend import embedding_meta
        chk = embedding_meta.check()
        if chk and not chk.get("match", True):
            log.warning("embedding 模型不一致：%s（可 POST /db/reindex-vectors 重建）", chk.get("message"))
    except Exception as exc:
        log.warning("embedding 模型检查失败（忽略）：%s", exc)
    recovered = hotspot.recover_ingest_tasks()
    if recovered:
        log.info("启动时清理了 %s 个未完成的收录任务", recovered)
    try:
        if hotspot.recover_crawl_status():
            log.info("启动时清理了残留的抓取运行状态")
    except Exception as exc:
        log.warning("启动时清理抓取状态失败（忽略）：%s", exc)
    try:
        from backend import ingest_pipeline as _ingest_pipeline
        n = _ingest_pipeline.recover_enrich_tasks()
        if n:
            log.info("启动时恢复 %s 个未完成的文档分析任务", n)
    except Exception as exc:
        log.warning("启动时恢复文档分析任务失败（忽略）：%s", exc)
    try:
        from backend import agent_approvals
        cleaned = agent_approvals.cleanup_approvals()
        if cleaned["expired"] or cleaned["deleted"]:
            log.info("启动时清理审批记录：过期 %s 条，删除 %s 条",
                     cleaned["expired"], cleaned["deleted"])
    except Exception as exc:
        log.warning("启动时清理审批记录失败（忽略）：%s", exc)
    scheduler.start()
    from backend import automations
    automations.start()


@app.on_event("shutdown")
async def shutdown():
    scheduler.stop()
    from backend import automations
    automations.stop()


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


@app.get("/system/info")
def system_info():
    """系统信息（监控 / 升级检查）：app 版本、schema 版本与待跑迁移、python、uptime。"""
    import platform
    import sys
    from backend import database as _db
    conn = get_connection()
    try:
        cur = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0
    finally:
        conn.close()
    latest = max(v for v, _, _ in _db.MIGRATIONS)
    pending = [v for v, _, _ in _db.MIGRATIONS if v > int(cur)]
    return {
        "app_version": app.version,
        "schema_version": int(cur),
        "schema_latest": latest,
        "pending_migrations": pending,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "uptime_seconds": round(_time.time() - _START_TIME, 1),
        "data_dir": str(_db.DATA_DIR),
    }


# ==================== 数据库备份 / 维护 ====================

@app.get("/db/backups")
def db_backups():
    """列出数据库备份（data/backups/，新的在前）。"""
    from backend import db_backup
    return {"backups": db_backup.list_backups()}


@app.get("/db/status")
def db_status():
    """数据库状态：schema 版本、文件大小、WAL、外键、FTS 一致性、chunks 孤儿。"""
    import os
    from backend import database
    from backend import fts_index
    from backend import db_backup
    conn = get_connection()
    try:
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        chunks_n = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        fts_n = conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
        fts_orphans = conn.execute(
            "SELECT COUNT(*) FROM chunks_fts WHERE chunk_id NOT IN (SELECT id FROM chunks)"
        ).fetchone()[0]
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        missing_vectors = conn.execute(
            "SELECT COUNT(*) FROM chunks WHERE COALESCE(vector_status, 'ok') != 'ok'"
        ).fetchone()[0]
    finally:
        conn.close()
    size = os.path.getsize(database.DB_PATH) if os.path.exists(database.DB_PATH) else 0
    try:
        from backend import embedding_meta
        emb = embedding_meta.check()
    except Exception:
        emb = None
    return {"schema_version": version, "documents": docs, "chunks": chunks_n,
            "fts_rows": fts_n, "fts_orphans": fts_orphans,
            "journal_mode": journal, "foreign_keys": bool(fk),
            "missing_vectors": missing_vectors, "embedding": emb,
            "auto_backup": db_backup.auto_backup_status(),
            "size_bytes": size}


@app.post("/db/reindex-vectors", dependencies=[Depends(require_admin)])
def db_reindex_vectors(limit: int = 100):
    """给缺向量的 chunk（vector_status != 'ok'）补算向量。"""
    from backend import chunk_service
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 1000 之间")
    result = chunk_service.reindex_missing_vectors(limit=limit)
    return {"ok": True, **result}


@app.post("/db/backup", dependencies=[Depends(require_admin)])
def db_backup_now(request: Request):
    """立即做一份一致性备份。"""
    from backend import db_backup
    try:
        path = db_backup.backup_now("manual")
    except Exception as exc:
        raise _internal_error("备份失败", exc, request)
    return {"ok": True, "name": path.name if path else "", "backups": db_backup.list_backups()}


class RestoreIn(BaseModel):
    name: str = ""


@app.post("/db/restore", dependencies=[Depends(require_admin)])
def db_restore(payload: RestoreIn, request: Request):
    """用备份覆盖主库（覆盖前会先把当前状态备份一份）。"""
    from backend import db_backup
    try:
        db_backup.restore(payload.name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise _internal_error("恢复失败", exc, request)
    return {"ok": True, "restored": payload.name}


@app.post("/db/vacuum", dependencies=[Depends(require_admin)])
def db_vacuum(request: Request):
    """VACUUM：压缩数据库碎片。"""
    from backend import db_backup
    try:
        sizes = db_backup.vacuum()
    except Exception as exc:
        raise _internal_error("VACUUM 失败", exc, request)
    return {"ok": True, **sizes}


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus 文本格式指标（进程内计数，手写 exposition 格式）。"""
    from fastapi.responses import PlainTextResponse
    from backend import metrics
    return PlainTextResponse(metrics.render(),
                             media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/metrics/retrieval")
def retrieval_metrics():
    """检索埋点（JSON）：调用数 / 平均耗时 / rerank 是否改了 top1 / 最近一次明细。"""
    from backend import metrics
    return metrics.retrieval_stats()


@app.get("/metrics/quality")
def quality_metrics():
    """收录质量与抓取健康（JSON）：最近抓取成功/失败、正文长度分布、重复率、噪音率。"""
    from backend import metrics
    return metrics.collect_ingest_quality()


@app.get("/knowledge/health")
def knowledge_health(request: Request):
    """当前用户的知识库健康度：文档状态 / enrich 状态 / 缺向量 / 解析 warning / 更新监视数。"""
    uid = _uid(request)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, title, filename, COALESCE(status, 'active') AS status, "
            "COALESCE(enrich, 'done') AS enrich, enrich_error, parse_meta, created_at "
            "FROM documents WHERE user_id = ? ORDER BY id DESC",
            (uid,),
        ).fetchall()
        chunk_row = conn.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN COALESCE(c.vector_status, 'ok') != 'ok' THEN 1 ELSE 0 END), 0) AS missing "
            "FROM chunks c JOIN documents d ON d.id = c.document_id WHERE d.user_id = ?",
            (uid,),
        ).fetchone()
        watch_enabled = conn.execute(
            "SELECT COUNT(*) FROM document_watch WHERE user_id = ? AND enabled = 1", (uid,)
        ).fetchone()[0]
        missing_rows = conn.execute(
            "SELECT d.id AS document_id, d.title, d.filename, COUNT(*) AS count "
            "FROM chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE d.user_id = ? AND COALESCE(c.vector_status, 'ok') != 'ok' "
            "GROUP BY d.id, d.title, d.filename ORDER BY count DESC LIMIT 20",
            (uid,),
        ).fetchall()
    finally:
        conn.close()

    counts = {"active": 0, "pending": 0, "skipped": 0}
    enrich_counts = {"pending": 0, "running": 0, "done": 0, "error": 0}
    warning_docs = 0
    warning_items = []
    failed_items = []
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        enrich_counts[row["enrich"]] = enrich_counts.get(row["enrich"], 0) + 1
        try:
            meta = json.loads(row["parse_meta"] or "{}")
            if meta.get("warnings"):
                warning_docs += 1
                if len(warning_items) < 20:
                    warning_items.append({
                        "document_id": row["id"],
                        "title": row["title"] or row["filename"],
                        "warnings": [str(w)[:300] for w in (meta.get("warnings") or [])[:5]],
                    })
        except Exception:
            pass
        if row["enrich"] == "error" and len(failed_items) < 20:
            failed_items.append({
                "document_id": row["id"],
                "title": row["title"] or row["filename"],
                "error": (row["enrich_error"] or "")[:300],
            })
    return {
        "documents": len(rows),
        "by_status": counts,
        "by_enrich": enrich_counts,
        "chunks": int(chunk_row["total"] or 0),
        "missing_vectors": int(chunk_row["missing"] or 0),
        "parse_warning_docs": warning_docs,
        "watch_enabled": int(watch_enabled or 0),
        "warning_items": warning_items,
        "failed_items": failed_items,
        "missing_vector_items": [
            {"document_id": r["document_id"], "title": r["title"] or r["filename"],
             "count": int(r["count"] or 0)}
            for r in missing_rows
        ],
    }


@app.get("/crawl/runs")
def crawl_runs(limit: int = 20):
    """每轮抓取账本：fetched / new_items / ingested / 成功失败源 / 耗时。"""
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 200 之间")
    from backend import hotspot
    return {"runs": hotspot.list_crawl_runs(limit)}


@app.get("/llm/info")
def llm_info():
    """当前 LLM 配置：provider=ollama（默认）或 openai-compatible（MKAI_LLM_BASE_URL）。"""
    from backend import llm
    return llm.llm_info()


@app.get("/llm/config")
def llm_config_get():
    """外部大模型配置（data/llm_config.json；环境变量优先）。"""
    from backend import llm
    return {"base_url": llm._openai_base_url(), "model": llm._openai_model(),
            "api_key": llm._openai_api_key()}


class LlmConfigIn(BaseModel):
    base_url: str = ""
    api_key: str = ""
    model: str = ""


@app.put("/llm/config", dependencies=[Depends(require_admin)])
def llm_config_put(payload: LlmConfigIn):
    """保存外部大模型配置到 data/llm_config.json（设置页用）。"""
    from backend import llm
    llm.save_config({"base_url": payload.base_url.strip().rstrip("/"),
                     "api_key": payload.api_key.strip(),
                     "model": payload.model.strip()})
    return llm.llm_info()


class VisionIn(BaseModel):
    prompt: str = "请描述这张图片的内容。"
    image_base64: str = ""


@app.post("/llm/vision")
def llm_vision(payload: VisionIn, request: Request):
    """图片理解：base64 图片 + prompt → 模型描述（外部视觉模型或 Ollama 视觉模型）。"""
    import base64 as _b64
    from backend import llm
    try:
        image_bytes = _b64.b64decode(payload.image_base64)
    except Exception:
        raise HTTPException(status_code=400, detail="image_base64 不是合法 base64")
    try:
        text = llm.chat_with_vision(payload.prompt, image_bytes)
    except Exception as exc:
        raise _internal_error("视觉模型调用失败", exc, request, status_code=502)
    return {"text": text}


@app.post("/llm/test")
def llm_test(request: Request):
    """测试当前 LLM 连接：发一句「回复 ok」。"""
    from backend import llm
    try:
        reply = llm.chat_with_llm("只回复两个字母：ok")
    except Exception as exc:
        raise _internal_error("连接失败", exc, request, status_code=502)
    return {"ok": True, "reply": reply[:100]}


@app.get("/settings")
def get_settings(request: Request):
    """设置页数据：模型 / 检索 / 系统 / 账户（检索和系统的可改项来自 app_settings）。"""
    from backend import llm
    from backend import auth as _auth
    from backend import app_settings, mcp_client

    info = llm.llm_info()
    model = {
        "provider": info.get("provider"),
        "model": info.get("model"),
        "base_url": info.get("base_url"),
        "vision": info.get("vision", False),
        "tools": info.get("tools", False),
    }
    snap = app_settings.snapshot()
    retrieval = {
        "rerank": snap["rerank"],
        "semantic_chunk": snap["semantic_chunk"],
        "retrieval_min_score": snap["retrieval_min_score"],
    }
    from backend import mailer
    system = {
        "rate_limit": snap["rate_limit"],
        "rate_window": snap["rate_window"],
        "auth_enabled": _auth.auth_enabled(),
        "mcp_servers": len(mcp_client.enabled_servers()),
        "agent_approval_tools": snap["agent_approval_tools"],
        "email": mailer.public_status(),
    }
    user = getattr(request.state, "user", None) or {}
    account = {"id": _uid(request), "username": user.get("username") or ""}
    return {"model": model, "retrieval": retrieval, "system": system,
            "account": account}


class SettingsIn(BaseModel):
    rerank: bool | None = None
    semantic_chunk: bool | None = None
    retrieval_min_score: float | None = None
    rate_limit: int | None = None
    rate_window: float | None = None
    agent_approval_tools: str | None = None


@app.put("/settings", dependencies=[Depends(require_admin)])
def put_settings(payload: SettingsIn):
    """改检索/系统设置（存 data/app_settings.json，立即生效）。"""
    from backend import app_settings
    cfg = app_settings.load()
    if payload.rerank is not None:
        cfg["rerank"] = payload.rerank
    if payload.semantic_chunk is not None:
        cfg["semantic_chunk"] = payload.semantic_chunk
    if payload.retrieval_min_score is not None:
        if payload.retrieval_min_score < 0 or payload.retrieval_min_score > 1:
            raise HTTPException(status_code=400, detail="检索相似度阈值需在 0~1 之间（0=不过滤）")
        cfg["retrieval_min_score"] = payload.retrieval_min_score
    if payload.rate_limit is not None:
        if payload.rate_limit < 0:
            raise HTTPException(status_code=400, detail="rate_limit 不能为负（0=关闭限流）")
        cfg["rate_limit"] = payload.rate_limit
    if payload.rate_window is not None:
        if payload.rate_window <= 0:
            raise HTTPException(status_code=400, detail="rate_window 必须大于 0")
        cfg["rate_window"] = payload.rate_window
    if payload.agent_approval_tools is not None:
        import re as _re
        patterns = [p.strip() for p in payload.agent_approval_tools.split(",") if p.strip()]
        if len(patterns) > 20:
            raise HTTPException(status_code=400, detail="需要确认的工具模式最多 20 个")
        for pattern in patterns:
            if not _re.fullmatch(r"[A-Za-z0-9_.*:-]+", pattern):
                raise HTTPException(status_code=400, detail=f"非法的工具模式：{pattern}")
        cfg["agent_approval_tools"] = patterns
    app_settings.save(cfg)
    return app_settings.snapshot()


@app.post("/settings/email/test", dependencies=[Depends(require_admin)])
def test_email_settings():
    """用当前 MKAI_SMTP_* 配置发一封测试邮件（只回结果，绝不回显密码）。"""
    from backend import mailer
    cfg = mailer.config()
    if not cfg:
        raise HTTPException(
            status_code=400,
            detail="未配置邮件推送（需设置 MKAI_SMTP_HOST 与 MKAI_SMTP_TO）",
        )
    ok = mailer.send_email(
        "[MyKnowledgeAI] 测试邮件",
        "这是一封来自 MyKnowledgeAI 的测试邮件，说明当前 SMTP 配置可用。",
        cfg=cfg,
        source="test",
    )
    if not ok:
        raise HTTPException(
            status_code=502,
            detail="测试邮件发送失败，请查看服务日志（SMTP 配置或网络问题）",
        )
    return {"ok": True, "to": list(cfg["to"]), "host": cfg["host"], "port": cfg["port"]}


# ==================== 用户主线（内容理解 Agent） ====================

def _get_mainline(uid):
    conn = get_connection()
    try:
        row = conn.execute("SELECT mainline FROM users WHERE id = ?", (uid,)).fetchone()
        return (row["mainline"] or "") if row else ""
    finally:
        conn.close()


@app.get("/profile/mainline")
def get_mainline(request: Request):
    """当前用户的主线（内容匹配用）。"""
    return {"mainline": _get_mainline(_uid(request))}


class MainlineIn(BaseModel):
    mainline: str = ""


@app.put("/profile/mainline")
def set_mainline(payload: MainlineIn, request: Request):
    """更新当前用户的主线。"""
    uid = _uid(request)
    mainline = (payload.mainline or "").strip()
    conn = get_connection()
    try:
        cur = conn.execute("UPDATE users SET mainline = ? WHERE id = ?", (mainline, uid))
        if cur.rowcount == 0:
            # 没开鉴权时 users 表可能没有 id=0 的行 → 插一个默认用户
            conn.execute(
                "INSERT OR IGNORE INTO users (id, username, password_hash, mainline) "
                "VALUES (0, 'local', '', ?)",
                (mainline,),
            )
            conn.commit()
            conn.execute("UPDATE users SET mainline = ? WHERE id = ?", (mainline, uid))
            conn.commit()
        conn.commit()
    finally:
        conn.close()
    return {"mainline": mainline}


class MemoryIn(BaseModel):
    content: str


@app.get("/memories")
def get_memories(request: Request, limit: int = 100):
    """当前用户的长期记忆列表（新的在前）。"""
    from backend import memory
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 500 之间")
    items = memory.list_memories(user_id=_uid(request), limit=limit)
    return {"memories": items, "total": len(items)}


@app.post("/memories")
def create_memory(payload: MemoryIn, request: Request):
    """新增一条长期记忆（偏好/背景/学习目标）。"""
    from backend import memory
    try:
        memory_id = memory.add_memory(_uid(request), payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": memory_id, "content": payload.content.strip()}


@app.delete("/memories/{memory_id}")
def remove_memory(memory_id: int, request: Request):
    """删除当前用户的一条长期记忆。"""
    from backend import memory
    if not memory.delete_memory(memory_id, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="记忆不存在")
    return {"ok": True, "deleted": memory_id}


@app.patch("/documents/{document_id}/status")
def set_document_status(document_id: int, payload: dict, request: Request):
    """手动处理待分类内容：status = active / pending / skipped。

    手动决定后把 enrich 标成 done —— 后台分析还没跑完也不会再覆盖你的决定。
    """
    status = payload.get("status")
    if status not in ("active", "pending", "skipped"):
        raise HTTPException(status_code=400, detail="status 只能是 active / pending / skipped")
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE documents SET status = ?, enrich = 'done' "
            "WHERE id = ? AND user_id = ?",
            (status, document_id, _uid(request)),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="文档不存在")
    finally:
        conn.close()
    return {"id": document_id, "status": status}


class IngestAskIn(BaseModel):
    title: str = ""
    note: dict = {}


@app.post("/ingest/ask")
def ingest_ask(payload: IngestAskIn, request: Request):
    """主动提问入口：内容拿不准时，返回 verdict + 一个确认问题（前端弹窗用）。"""
    from backend import content_judge
    uid = _uid(request)
    verdict = content_judge.judge(payload.title, payload.note or {},
                                   mainline=_get_mainline(uid))
    question = ""
    if verdict["verdict"] == "pending":
        question = "这份内容和你当前主线不太搭，要入库（放到待分类）还是直接跳过？"
    elif verdict["verdict"] == "match":
        question = ""
    return {"verdict": verdict["verdict"], "reason": verdict["reason"],
            "recommend": verdict.get("recommend", ""), "question": question}


# 文档上传接口 POST
@app.post("/documents/upload")
def upload_document(request: Request, file: UploadFile = File(...)):
    """上传文档（同步函数，FastAPI 自动放到线程池，不阻塞事件循环）。"""

    import hashlib
    import os as _os
    from backend import doc_parse

    # 只允许支持的扩展名：txt / md / pdf / docx / srt / vtt / html / htm / 图片
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in doc_parse.SUPPORTED_EXTS:
        raise HTTPException(
            status_code=400,
            detail="只支持 .txt / .md / .pdf / .docx / .srt / .vtt / .html / .htm / 图片文件",
        )

    # 读取上传文件（限制大小，防止超大文件打满内存/CPU）
    try:
        max_mb = int(_os.environ.get("MKAI_MAX_UPLOAD_MB", "20") or "20")
    except ValueError:
        max_mb = 20
    max_bytes = max(max_mb, 1) * 1024 * 1024
    content_bytes = file.file.read(max_bytes + 1)
    if len(content_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail=f"文件过大（上限 {max_mb}MB）")
    log.info("上传文件：%s（%d 字节）", file.filename, len(content_bytes))

    # E：MD5 去重（同一用户重复传同一文件 → 直接跳过）
    md5 = hashlib.md5(content_bytes).hexdigest()
    uid = _uid(request)
    with get_connection() as conn:
        dup = conn.execute(
            "SELECT id, title FROM documents WHERE user_id = ? AND md5 = ?",
            (uid, md5),
        ).fetchone()
    if dup:
        return {"message": "重复内容，已跳过", "duplicate": True,
                "document_id": dup["id"], "title": dup["title"]}

    try:
        content, parse_meta = doc_parse.extract_text_with_meta(file.filename, content_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise _internal_error("文件解析失败", exc, request, status_code=400)

    if not content.strip():
        raise HTTPException(status_code=400, detail="没能从文件里抽到文本内容")

    # 保存原始文档（笔记/判定稍后由后台管线补上；先落库可立即检索）
    title = Path(file.filename).stem
    parse_meta_json = json.dumps(parse_meta or {}, ensure_ascii=False)
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO documents
            (filename, content, user_id, title, status, md5, enrich, parse_meta)
            VALUES (?, ?, ?, ?, 'pending', ?, 'pending', ?)
            """,
            (file.filename, content, uid, title, md5, parse_meta_json),
        )
        document_id = cursor.lastrowid

    log.info("准备保存知识片段：document_id=%s", document_id)
    total_chunks = save_document_chunks(
        document_id,
            content
    )
    log.info("知识片段保存完成：document_id=%s，chunks=%s", document_id, total_chunks)

    # 后台：生成结构化笔记 + 对照主线判定（不阻塞上传响应）
    from backend import ingest_pipeline
    ingest_pipeline.start_analyze(document_id, title, content, uid)

    # 返回结果（verdict 稍后前端轮询 enrich 状态拿到）
    return {
        "message": "文档上传成功，自动切片完成（笔记与主线判定在后台生成）",
        "document_id": document_id,
        "filename": file.filename,
        "total_chunks": total_chunks,
        "enrich": "pending",
        "parse_meta": parse_meta,
    }


MAX_IMPORT_DOCUMENTS = 500


def _normalize_import_summary(item: dict):
    """导入时的笔记/标签：summary 可为 dict 或 JSON 字符串，兼容顶层 tags 列表。"""
    raw = item.get("summary")
    summary = None
    if isinstance(raw, dict):
        summary = json.dumps(raw, ensure_ascii=False)
    elif isinstance(raw, str) and raw.strip():
        summary = raw
    tags = item.get("tags")
    if isinstance(tags, list):
        cleaned = []
        for tag in tags:
            if not isinstance(tag, str):
                continue
            value = " ".join(tag.split()).strip()
            if value and value not in cleaned:
                cleaned.append(value)
        if cleaned and summary is None:
            summary = json.dumps({"tags": cleaned[:20]}, ensure_ascii=False)
    return summary


def _normalize_import_parse_meta(item: dict):
    """导入的解析元数据：dict 或 JSON 字符串；不合法/缺失按 None。"""
    raw = item.get("parse_meta")
    meta = None
    if isinstance(raw, dict):
        meta = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            meta = parsed
    if meta is None:
        return None
    try:
        return json.dumps(meta, ensure_ascii=False)
    except Exception:
        return None


def _normalize_import_space_id(item: dict, uid: int) -> int:
    """导入的空间归属：只接受属于当前用户的空间，否则回退未分组 0。"""
    raw = item.get("space_id")
    if isinstance(raw, bool):
        return 0
    try:
        space_id = int(raw)
    except (TypeError, ValueError):
        return 0
    if space_id <= 0:
        return 0
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id FROM spaces WHERE id = ? AND user_id = ?",
            (space_id, uid),
        ).fetchone()
    return space_id if row else 0


def _normalize_import_created_at(item: dict):
    """导入的 created_at：合法的 ISO / SQLite 时间字符串才保留，否则用当前时间。"""
    raw = item.get("created_at")
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value or len(value) > 40:
        return None
    try:
        text = value[:-1] + "+00:00" if value.endswith("Z") else value
        datetime.fromisoformat(text)
    except ValueError:
        return None
    return value


@app.post("/documents/import")
def import_documents(payload: dict, request: Request):
    """从 GET /export 的 JSON 导入恢复文档。

    按 md5 去重，保留标题/来源/笔记/标签/状态、所属知识空间（仅本人）、
    解析元数据 parse_meta 与 created_at（非法字段忽略并回退默认值）。
    """
    import hashlib

    documents = payload.get("documents")
    if not isinstance(documents, list):
        raise HTTPException(status_code=400, detail="导入文件格式不正确：缺少 documents 列表")
    if len(documents) > MAX_IMPORT_DOCUMENTS:
        raise HTTPException(
            status_code=400,
            detail=f"一次最多导入 {MAX_IMPORT_DOCUMENTS} 篇文档",
        )

    uid = _uid(request)
    imported = skipped = failed = 0
    for item in documents:
        if not isinstance(item, dict):
            failed += 1
            continue
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            failed += 1
            continue

        md5 = hashlib.md5(content.encode("utf-8")).hexdigest()
        with get_connection() as conn:
            dup = conn.execute(
                "SELECT id FROM documents WHERE user_id = ? AND md5 = ?",
                (uid, md5),
            ).fetchone()
        if dup:
            skipped += 1
            continue

        title = item.get("title")
        title = title.strip() if isinstance(title, str) else ""
        filename = item.get("filename")
        filename = filename.strip() if isinstance(filename, str) else ""
        if not title:
            title = Path(filename).stem if filename else "导入文档"
        if not filename:
            filename = title + ".md"
        source_url = item.get("source_url")
        source_url = source_url.strip() if isinstance(source_url, str) else ""
        status = item.get("status")
        if status not in ("active", "pending", "skipped"):
            status = "active"
        summary = _normalize_import_summary(item)
        space_id = _normalize_import_space_id(item, uid)
        parse_meta = _normalize_import_parse_meta(item)
        created_at = _normalize_import_created_at(item)

        try:
            with get_connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO documents
                    (filename, content, user_id, title, source_url, summary, status, md5,
                     enrich, space_id, parse_meta, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'done', ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
                    """,
                    (filename, content, uid, title, source_url or None,
                     summary, status, md5, space_id, parse_meta, created_at),
                )
                document_id = cursor.lastrowid
        except Exception as exc:
            log.warning("导入文档落库失败：%s: %s", type(exc).__name__, exc)
            failed += 1
            continue

        try:
            save_document_chunks(document_id, content)
        except Exception as exc:
            log.warning("导入文档切片失败（不阻断）：document_id=%s %s", document_id, exc)
            try:
                with get_connection() as conn:
                    conn.execute(
                        "UPDATE chunks SET vector_status = 'missing', vector_error = ? "
                        "WHERE document_id = ?",
                        (str(exc)[:300], document_id),
                    )
                    conn.commit()
            except Exception:
                pass
        imported += 1

    return {"ok": True, "imported": imported, "skipped": skipped, "failed": failed}


class UrlIngestRequest(BaseModel):
    url: str
    title: str = ""
    text: str = ""   # 手动粘贴正文（自动抓取失败时兜底）


def _guess_url_title(url, text):
    """从正文首行或 URL 末段猜一个可读标题。"""
    from urllib.parse import urlparse

    for line in (text or "").splitlines():
        line = line.strip()
        if 4 <= len(line) <= 80:
            return line
    parsed = urlparse(url)
    seg = parsed.path.rstrip("/").rsplit("/", 1)[-1]
    return (seg or parsed.netloc or url)[:80]


@app.post("/documents/from-url")
def ingest_from_url(payload: UrlIngestRequest, request: Request):
    """网页一键收录：抓正文 → 去重 → 切片向量 → 后台生成笔记。"""
    import hashlib

    from backend import extract as extract_mod

    url = (payload.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL 不能为空")

    manual = (payload.text or "").strip()
    if manual:
        ok, reason = extract_mod.validate_url(url)
        if not ok:
            raise HTTPException(status_code=400, detail=reason)
        text, backend = manual, "manual"
    else:
        try:
            text, backend = extract_mod.extract_article(url)
        except extract_mod.ExtractFailed as exc:
            raise HTTPException(status_code=400, detail=f"正文抓取失败：{exc.reason}")

    text = (text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="没有抓到正文内容")

    md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
    uid = _uid(request)
    with get_connection() as conn:
        dup = conn.execute(
            "SELECT id, title FROM documents WHERE user_id = ? AND (md5 = ? OR source_url = ?)",
            (uid, md5, url),
        ).fetchone()
    if dup:
        return {"message": "重复内容，已跳过", "duplicate": True,
                "document_id": dup["id"], "title": dup["title"]}

    title = (payload.title or "").strip() or _guess_url_title(url, text)
    from backend import dedupe
    similar = dedupe.find_similar_document(uid, title, source_url=url)
    if similar:
        return {"message": "已存在相似文档，已跳过", "duplicate": True,
                "similar": True, "document_id": similar["document_id"],
                "title": similar["title"], "similarity": similar["similarity"]}
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO documents (filename, content, source_url, user_id, title, status, md5, enrich)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, 'pending')
            """,
            (title[:100], text, url, uid, title, md5),
        )
        document_id = cursor.lastrowid

    total_chunks = save_document_chunks(document_id, text)

    from backend import ingest_pipeline
    ingest_pipeline.start_analyze(document_id, title, text, uid)

    return {
        "message": "网页已收录，切片完成（笔记与主线判定在后台生成）",
        "document_id": document_id,
        "title": title,
        "source_url": url,
        "extract_backend": backend,
        "total_chunks": total_chunks,
        "enrich": "pending",
    }


def _parse_note(summary):
    """documents.summary 存的是笔记 JSON 字符串，这里转成 dict。"""
    if not summary:
        return None
    try:
        data = json.loads(summary)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _row_to_document(row):
    """知识库列表行 → 前端文档卡片结构（摘要不返回全文）。"""
    note = _parse_note(row["summary"]) or {}
    return {
        "id": row["id"],
        "title": row["title"] or row["filename"],
        "source_url": row["source_url"],
        "created_at": row["created_at"],
        "published_at": row["published_at"],
        "chunk_count": row["chunk_count"],
        # 列表只给摘要，点进去再拿全文，避免一次返回几 MB
        "tldr": note.get("tldr", ""),
        "tags": note.get("tags") or [],
        "has_note": bool(note),
        "status": row["status"] or "active",
        "recommend": row["recommend"] or "",
        "difficulty": note.get("difficulty", ""),
        "domain": note.get("domain", ""),
        "enrich": row["enrich"] or "done",
        "enrich_error": row["enrich_error"] or "",
        "space_id": row["space_id"] or 0,
    }


@app.get("/documents")
def list_documents(request: Request, limit: int = 0, offset: int = 0,
                   space_id: int | None = None, q: str = "",
                   status: str = "", tag: str = ""):
    """知识库列表：带笔记摘要、标签、片段数，支持服务端搜索/筛选/分页。

    - q：关键词，匹配标题/文件名/摘要（含标签与摘要文本）/正文，忽略大小写（ASCII）
    - status：active / pending / skipped（非法 400）
    - tag：按标签精确匹配（忽略大小写）
    - space_id：0 = 未分组，>0 = 指定知识空间；不传 = 全部
    - 分页：limit=0（默认）返回全部（向后兼容）；limit>0 返回 [offset, offset+limit)；
      返回里 total 是过滤后的总数，documents 是当前这一页
    """
    if limit < 0 or offset < 0:
        raise HTTPException(status_code=400, detail="limit / offset 不能为负")
    if limit > 200:
        raise HTTPException(status_code=400, detail="limit 最大 200")
    if space_id is not None and space_id < 0:
        raise HTTPException(status_code=400, detail="space_id 不能为负")
    keyword = (q or "").strip()
    status_filter = (status or "").strip()
    tag_filter = (tag or "").strip()
    if status_filter and status_filter not in ("active", "pending", "skipped"):
        raise HTTPException(status_code=400, detail="status 只能是 active / pending / skipped")

    where = ["d.user_id = ?"]
    args = [_uid(request)]
    if space_id is not None:
        where.append("COALESCE(d.space_id, 0) = ?")
        args.append(space_id)
    if status_filter:
        where.append("COALESCE(d.status, 'active') = ?")
        args.append(status_filter)
    if keyword:
        escaped = (
            keyword.lower()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        where.append(
            "(LOWER(COALESCE(d.title, '')) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(d.filename, '')) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(d.summary, '')) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(d.content, '')) LIKE ? ESCAPE '\\')"
        )
        args.extend([pattern, pattern, pattern, pattern])
    where_sql = " WHERE " + " AND ".join(where)

    select_sql = """
        SELECT d.id, d.title, d.filename, d.source_url, d.created_at, d.summary,
               (SELECT MAX(i.published_at) FROM items i WHERE i.document_id = d.id)
                   AS published_at,
               d.status, d.recommend, d.enrich, d.enrich_error, d.space_id,
               COUNT(c.id) AS chunk_count
        FROM documents d
        LEFT JOIN chunks c ON c.document_id = d.id
    """
    group_sql = " GROUP BY d.id ORDER BY d.id DESC"
    with get_connection() as conn:
        if tag_filter:
            # 标签存在 summary JSON 里：取出过滤后的行在 Python 侧精确匹配后再分页
            rows = conn.execute(select_sql + where_sql + group_sql, args).fetchall()
            want = tag_filter.lower()
            documents = []
            for row in rows:
                doc = _row_to_document(row)
                if any(str(item).strip().lower() == want for item in doc["tags"]):
                    documents.append(doc)
            total = len(documents)
            if limit > 0:
                documents = documents[offset:offset + limit]
        else:
            count_row = conn.execute(
                "SELECT COUNT(*) AS c FROM documents d" + where_sql, args
            ).fetchone()
            total = int(count_row["c"] or 0) if count_row else 0
            sql = select_sql + where_sql + group_sql
            page_args = list(args)
            if limit > 0:
                sql += " LIMIT ? OFFSET ?"
                page_args.extend([limit, offset])
            rows = conn.execute(sql, page_args).fetchall()
            documents = [_row_to_document(row) for row in rows]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "documents": documents
    }


@app.get("/tags")
def list_tags(request: Request, limit: int = 50):
    """当前用户知识库的标签统计（按文档数降序，同文档内重复标签只计一次）。"""
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 200 之间")
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT summary FROM documents WHERE user_id = ? "
            "AND summary IS NOT NULL AND summary != ''",
            (_uid(request),),
        ).fetchall()
    counts = {}
    for row in rows:
        note = _parse_note(row["summary"]) or {}
        seen = set()
        for raw in note.get("tags") or []:
            name = str(raw).strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            counts[name] = counts.get(name, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0].lower()))
    return {
        "total": len(ordered),
        "tags": [{"tag": tag, "count": count} for tag, count in ordered[:limit]],
    }


class TagRenameIn(BaseModel):
    old: str = ""
    new: str = ""


class TagDeleteIn(BaseModel):
    tag: str = ""


def _normalize_tag_name(value):
    return " ".join(str(value or "").split()).strip()


def _note_tag_list(note):
    raw = note.get("tags")
    if not isinstance(raw, list):
        return []
    tags = []
    seen = set()
    for item in raw:
        name = _normalize_tag_name(item)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        tags.append(name)
    return tags


def _rewrite_tags_for_user(uid, transform):
    """遍历当前用户文档的 note.tags 并按 transform(tags) 写回，返回 (affected, limited)。"""
    affected = 0
    limited = 0
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, summary FROM documents WHERE user_id = ? "
            "AND summary IS NOT NULL AND summary != ''",
            (uid,),
        ).fetchall()
        for row in rows:
            note = _parse_note(row["summary"]) or {}
            existing = _note_tag_list(note)
            merged, changed, over_limit = transform(existing)
            if over_limit:
                limited += 1
                continue
            if not changed or merged == existing:
                continue
            note["tags"] = merged
            conn.execute(
                "UPDATE documents SET summary = ? WHERE id = ? AND user_id = ?",
                (json.dumps(note, ensure_ascii=False), row["id"], uid),
            )
            affected += 1
        conn.commit()
    finally:
        conn.close()
    return affected, limited


@app.post("/tags/rename")
def rename_tag(payload: TagRenameIn, request: Request):
    """把当前用户文档里的某个标签改名（忽略大小写匹配，自动去重合并）。"""
    old = _normalize_tag_name(payload.old)
    new = _normalize_tag_name(payload.new)
    if not old:
        raise HTTPException(status_code=400, detail="旧标签不能为空")
    if not new:
        raise HTTPException(status_code=400, detail="新标签不能为空")
    if len(new) > MAX_TAG_LEN:
        raise HTTPException(
            status_code=400, detail=f"单个标签不能超过 {MAX_TAG_LEN} 个字符"
        )
    old_lower = old.lower()

    def transform(tags):
        if old == new:
            return tags, False, False
        merged = []
        changed = False
        for tag in tags:
            if tag.lower() == old_lower:
                target = new
                changed = True
            else:
                target = tag
            if not any(existing.lower() == target.lower() for existing in merged):
                merged.append(target)
        if len(merged) > MAX_BULK_TAGS:
            return merged, changed, True
        return merged, changed, False

    affected, limited = _rewrite_tags_for_user(_uid(request), transform)
    return {"ok": True, "old": old, "new": new,
            "affected": affected, "limited": limited}


@app.post("/tags/delete")
def delete_tag(payload: TagDeleteIn, request: Request):
    """从当前用户所有文档的 note.tags 里移除某个标签（忽略大小写）。"""
    name = _normalize_tag_name(payload.tag)
    if not name:
        raise HTTPException(status_code=400, detail="标签不能为空")
    target_lower = name.lower()

    def transform(tags):
        merged = [tag for tag in tags if tag.lower() != target_lower]
        return merged, len(merged) != len(tags), False

    affected, _ = _rewrite_tags_for_user(_uid(request), transform)
    return {"ok": True, "tag": name, "affected": affected}


class SpaceCreate(BaseModel):
    """POST /spaces 请求体：空间名称 + 可选说明。"""
    name: str
    description: str = ""


class SpaceUpdate(BaseModel):
    """PATCH /spaces/{id} 请求体：只改传了的字段（名称/说明/排序/归档）。"""
    name: str | None = None
    description: str | None = None
    sort_order: int | None = None
    archived: bool | None = None


class DocumentSpaceUpdate(BaseModel):
    """PATCH /documents/{id}/space 请求体：0 = 未分组。"""
    space_id: int = 0


@app.get("/spaces")
def list_spaces(request: Request, include_archived: bool = False):
    """当前用户的知识空间列表（含未分组文档数；默认隐藏已归档空间）。"""
    uid = _uid(request)
    items = spaces.list_spaces(user_id=uid, include_archived=include_archived)
    return {
        "total": len(items),
        "ungrouped": spaces.ungrouped_count(user_id=uid),
        "spaces": items,
    }


@app.post("/spaces")
def create_space(payload: SpaceCreate, request: Request):
    """新建知识空间。"""
    try:
        space = spaces.create_space(payload.name, payload.description, user_id=_uid(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return space


@app.patch("/spaces/{space_id}")
def update_space(space_id: int, payload: SpaceUpdate, request: Request):
    """修改知识空间名称/说明/排序/归档（只改传了的字段）。"""
    fields = payload.model_dump(exclude_unset=True)
    try:
        space = spaces.update_space(
            space_id, name=fields.get("name"), description=fields.get("description"),
            sort_order=fields.get("sort_order"), archived=fields.get("archived"),
            user_id=_uid(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if space is None:
        raise HTTPException(status_code=404, detail="知识空间不存在")
    return space


@app.delete("/spaces/{space_id}")
def delete_space(space_id: int, request: Request):
    """删除知识空间：其中文档移回未分组，不删除文档。"""
    if not spaces.delete_space(space_id, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="知识空间不存在")
    return {"deleted": True, "space_id": space_id}


@app.patch("/documents/{document_id}/space")
def update_document_space(document_id: int, payload: DocumentSpaceUpdate, request: Request):
    """把文档归到某个知识空间（space_id=0 移回未分组）。"""
    try:
        result = spaces.set_document_space(document_id, payload.space_id,
                                           user_id=_uid(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return result


# 获取指定文档内容
@app.get("/documents/{document_id}")
def get_document(document_id: int, request: Request):
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, filename, title, content, source_url, summary, created_at,
                   (SELECT MAX(i.published_at) FROM items i WHERE i.document_id = documents.id)
                       AS published_at,
                   (SELECT COUNT(*) FROM chunks c WHERE c.document_id = documents.id)
                       AS chunk_count,
                   status, recommend, enrich, enrich_error, space_id, parse_meta
            FROM documents
            WHERE id = ? AND user_id = ?
            """,
            (document_id, _uid(request))
        ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="文档不存在"
        )

    data = dict(row)
    # 笔记单独给一份解析好的，前端不用自己 JSON.parse
    data["note"] = _parse_note(data.get("summary"))
    data["enrich"] = data.get("enrich") or "done"
    raw_meta = data.get("parse_meta")
    parsed_meta = None
    if raw_meta:
        try:
            parsed_meta = json.loads(raw_meta) if isinstance(raw_meta, str) else raw_meta
        except Exception:
            parsed_meta = None
    data["parse_meta"] = parsed_meta if isinstance(parsed_meta, dict) else None
    return data


@app.get("/documents/{document_id}/related")
def document_related(document_id: int, request: Request, top_k: int = 5):
    """跨文档知识关联：返回与当前文档最相似的其他文档（同用户范围内）。"""
    from backend import related
    if top_k < 1 or top_k > 20:
        raise HTTPException(status_code=400, detail="top_k 必须在 1 到 20 之间")
    items = related.related_documents(document_id, _uid(request), top_k=top_k)
    if items is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"document_id": document_id, "related": items}


@app.get("/documents/{document_id}/enrich")
def document_enrich_status(document_id: int, request: Request):
    """轮询内容理解 Agent 的后台分析状态：pending / running / done / error。"""
    from backend import ingest_pipeline
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id FROM documents WHERE id = ? AND user_id = ?",
            (document_id, _uid(request)),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="文档不存在")
    return ingest_pipeline.enrich_status(document_id)


@app.post("/documents/{document_id}/reanalyze")
def reanalyze_document(document_id: int, request: Request):
    """重新生成一篇文档的 AI 笔记与主线判定（仅本人；分析进行中返回 409 防并发）。"""
    from backend import ingest_pipeline
    uid = _uid(request)
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, title, content, enrich FROM documents WHERE id = ? AND user_id = ?",
            (document_id, uid),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    if (row["enrich"] or "") in ("pending", "running"):
        raise HTTPException(status_code=409, detail="文档分析进行中，请稍后再试")
    ingest_pipeline.start_analyze(
        document_id, row["title"] or "", row["content"] or "", uid
    )
    return {"ok": True, "document_id": document_id, "enrich": "pending"}


class NoteEdit(BaseModel):
    """PATCH /documents/{id}/note 的请求体：只改传了的字段（model_dump(exclude_unset)）。"""
    tldr: str | None = None
    problem: str | None = None
    points: list[str] | None = None
    lecture: str | None = None
    tags: list[str] | None = None


@app.patch("/documents/{document_id}/note")
def update_document_note(document_id: int, payload: NoteEdit, request: Request):
    """编辑一篇文档的 AI 笔记（部分字段）：tldr / problem / points / lecture / tags。

    只覆盖 payload 里出现的字段；没传的保持原样。tags 也在这里改。
    """
    data = payload.model_dump(exclude_unset=True)

    # 清洗：tags / points 去空白、去空串
    for field in ("tags", "points"):
        if field in data and data[field] is not None:
            data[field] = [s.strip() for s in data[field] if str(s).strip()]
    if data.get("tags") is not None and len(data["tags"]) > 20:
        raise HTTPException(status_code=400, detail="tags 最多 20 个")

    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, summary FROM documents WHERE id = ? AND user_id = ?",
            (document_id, _uid(request)),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="文档不存在")

        note = _parse_note(row["summary"]) or {}
        note.update(data)
        conn.execute(
            "UPDATE documents SET summary = ? WHERE id = ?",
            (json.dumps(note, ensure_ascii=False), document_id),
        )
        conn.commit()

    return {"id": document_id, "note": note}


@app.delete("/documents/{document_id}")
def delete_document(document_id: int, request: Request):
    """硬删：文档和它的片段一起删。

    items（热点条目）保留，只把 document_id 置空，之后想收录还能再收录。
    SQLite 默认不开外键约束，所以 chunks 要手动删，不能指望 CASCADE。
    """
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id FROM documents WHERE id = ? AND user_id = ?",
            (document_id, _uid(request)),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="文档不存在")

        from backend import fts_index
        # 顺序很重要：先删 FTS（它要用 chunks 里的 document_id 找行），再删 chunks
        fts_index.delete_document_chunks(conn, document_id)
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        conn.execute(
            "UPDATE items SET document_id = NULL WHERE document_id = ?",
            (document_id,)
        )
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "deleted": document_id}


MAX_BULK_DOCUMENTS = 100
MAX_BULK_TAGS = 20
MAX_TAG_LEN = 50
BULK_TAG_ACTIONS = ("add_tags", "remove_tags")


class DocumentBulkIn(BaseModel):
    ids: list[int] = []
    action: str = ""
    space_id: int | None = None
    tags: list[str] = []


@app.post("/documents/bulk")
def bulk_documents(payload: DocumentBulkIn, request: Request):
    """批量操作文档：delete 硬删 / move_space 移动空间 / add_tags、remove_tags 批量标签。

    - ids 去重保序，最多 MAX_BULK_DOCUMENTS 条；只影响当前用户自己的文档，
      不存在或不属于当前用户的 id 计入 skipped（不报错）
    - move_space 的 space_id：0=未分组，>0 必须是当前用户已有的知识空间
    - delete 与单篇删除一致：先删 FTS/chunks，再删 documents，items.document_id 置空
    - add_tags/remove_tags：tags 去空白、去重后 1..MAX_BULK_TAGS 个（单个 ≤ MAX_TAG_LEN 字）；
      合并/移除写回 documents.summary 的 note.tags；合并后超过 20 个标签的文档不修改并计入 limited；
      affected 只计标签实际发生变化的本人文档
    """
    action = (payload.action or "").strip()
    if action not in ("delete", "move_space", *BULK_TAG_ACTIONS):
        raise HTTPException(
            status_code=400,
            detail="action 只支持 delete、move_space、add_tags 或 remove_tags",
        )

    ids = []
    seen = set()
    for raw in payload.ids or []:
        try:
            doc_id = int(raw)
        except (TypeError, ValueError):
            continue
        if doc_id > 0 and doc_id not in seen:
            seen.add(doc_id)
            ids.append(doc_id)
    if not ids:
        raise HTTPException(status_code=400, detail="ids 不能为空")
    if len(ids) > MAX_BULK_DOCUMENTS:
        raise HTTPException(
            status_code=400, detail=f"最多批量操作 {MAX_BULK_DOCUMENTS} 篇文档"
        )

    uid = _uid(request)
    space_id = payload.space_id
    tags = []
    if action in BULK_TAG_ACTIONS:
        for raw in payload.tags or []:
            tag = " ".join(str(raw).split()).strip()
            if not tag:
                continue
            if len(tag) > MAX_TAG_LEN:
                raise HTTPException(
                    status_code=400, detail=f"单个标签不能超过 {MAX_TAG_LEN} 个字符"
                )
            if tag not in tags:
                tags.append(tag)
        if not tags:
            raise HTTPException(status_code=400, detail="tags 不能为空")
        if len(tags) > MAX_BULK_TAGS:
            raise HTTPException(status_code=400, detail=f"tags 最多 {MAX_BULK_TAGS} 个")
    if action == "move_space":
        if space_id is None:
            raise HTTPException(status_code=400, detail="move_space 需要 space_id（0=未分组）")
        try:
            space_id = int(space_id)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="space_id 必须是整数")
        if space_id < 0:
            raise HTTPException(status_code=400, detail="space_id 不能为负")
        if space_id > 0 and spaces.get_space(space_id, user_id=uid) is None:
            raise HTTPException(status_code=400, detail="知识空间不存在")

    affected = 0
    limited = 0
    conn = get_connection()
    try:
        placeholders = ",".join("?" for _ in ids)
        if action in BULK_TAG_ACTIONS:
            rows = conn.execute(
                f"SELECT id, summary FROM documents WHERE id IN ({placeholders}) "
                "AND user_id = ?",
                [*ids, uid],
            ).fetchall()
            for row in rows:
                note = _parse_note(row["summary"]) or {}
                raw_tags = note.get("tags")
                existing = []
                if isinstance(raw_tags, list):
                    existing = [str(t).strip() for t in raw_tags if str(t).strip()]
                if action == "add_tags":
                    merged = list(existing)
                    for tag in tags:
                        if tag not in merged:
                            merged.append(tag)
                    if len(merged) > MAX_BULK_TAGS:
                        limited += 1
                        continue
                else:
                    merged = [t for t in existing if t not in tags]
                if merged == existing:
                    continue
                note["tags"] = merged
                conn.execute(
                    "UPDATE documents SET summary = ? WHERE id = ? AND user_id = ?",
                    (json.dumps(note, ensure_ascii=False), row["id"], uid),
                )
                affected += 1
        else:
            rows = conn.execute(
                f"SELECT id FROM documents WHERE id IN ({placeholders}) AND user_id = ?",
                [*ids, uid],
            ).fetchall()
            owned = [row["id"] for row in rows]
            if owned:
                owned_marks = ",".join("?" for _ in owned)
                if action == "move_space":
                    conn.execute(
                        f"UPDATE documents SET space_id = ? WHERE id IN ({owned_marks}) "
                        "AND user_id = ?",
                        [space_id, *owned, uid],
                    )
                else:
                    from backend import fts_index
                    for doc_id in owned:
                        fts_index.delete_document_chunks(conn, doc_id)
                    conn.execute(f"DELETE FROM chunks WHERE document_id IN ({owned_marks})", owned)
                    conn.execute(
                        f"DELETE FROM documents WHERE id IN ({owned_marks}) AND user_id = ?",
                        [*owned, uid],
                    )
                    conn.execute(
                        f"UPDATE items SET document_id = NULL WHERE document_id IN ({owned_marks})",
                        owned,
                    )
                affected = len(owned)
        conn.commit()
    finally:
        conn.close()

    out = {
        "ok": True,
        "action": action,
        "requested": len(ids),
        "affected": affected,
        "skipped": len(ids) - affected,
    }
    if action == "move_space":
        out["space_id"] = space_id
    if action in BULK_TAG_ACTIONS:
        out["tags"] = tags
        out["limited"] = limited
    return out


@app.get("/stats")
def library_stats(request: Request):
    """知识库概览数字：顶部那一排卡片用（按当前用户过滤）。"""
    uid = _uid(request)
    with get_connection() as conn:
        documents = conn.execute(
            "SELECT COUNT(*) c FROM documents WHERE user_id = ?", (uid,)
        ).fetchone()["c"]
        chunks = conn.execute(
            "SELECT COUNT(*) c FROM chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE d.user_id = ?", (uid,)
        ).fetchone()["c"]
        items = conn.execute("SELECT COUNT(*) c FROM items").fetchone()["c"]
        ingested = conn.execute(
            "SELECT COUNT(*) c FROM items WHERE document_id IS NOT NULL"
        ).fetchone()["c"]
        # documents.created_at 是 UTC 的 CURRENT_TIMESTAMP
        today = conn.execute(
            "SELECT COUNT(*) c FROM documents WHERE user_id = ? AND date(created_at) = date('now')",
            (uid,),
        ).fetchone()["c"]
        urls = conn.execute(
            "SELECT source_url FROM documents WHERE user_id = ?", (uid,)
        ).fetchall()

    hosts = {}
    for row in urls:
        url = row["source_url"]
        if not url:
            host = "手动上传"
        else:
            parts = url.split("/")
            host = parts[2].replace("www.", "") if len(parts) > 2 else url
        hosts[host] = hosts.get(host, 0) + 1

    top_hosts = sorted(hosts.items(), key=lambda kv: kv[1], reverse=True)[:5]

    return {
        "documents": documents,
        "chunks": chunks,
        "items": items,
        "ingested_items": ingested,
        "today_new": today,
        "top_sources": [{"host": h, "count": c} for h, c in top_hosts],
    }
# 查询指定文档的所有知识片段
@app.get("/documents/{document_id}/chunks")
def list_document_chunks(document_id: int, request: Request):

    with get_connection() as conn:

        # 检查文档是否存在（+ 归属）
        document = conn.execute(
            "SELECT id, filename FROM documents WHERE id = ? AND user_id = ?",
            (document_id, _uid(request))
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
def get_chunk(chunk_id: int, request: Request):

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.created_at
            FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE c.id = ? AND d.user_id = ?
            """,
            (chunk_id, _uid(request))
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
    request: Request,
    query: str,
    top_k: int = 3,
    tag: str = "",
    date_from: str = "",
    date_to: str = "",
    source: str = "",
    space_id: int | None = None,
    document_ids: str = "",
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
    if space_id is not None and space_id < 0:
        raise HTTPException(status_code=400, detail="space_id 不能为负")

    filters = {k: v for k, v in (("tag", tag), ("date_from", date_from),
                                  ("date_to", date_to), ("source", source)) if v}
    if space_id is not None:
        filters["space_id"] = str(space_id)
    if document_ids.strip():
        try:
            filters["document_ids"] = [int(x) for x in document_ids.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(status_code=400, detail="document_ids 必须是逗号分隔的正整数")
    from backend import app_settings
    results = hybrid_search(
        query=query,
        top_k=top_k,
        use_rerank=app_settings.use_rerank(),
        user_id=_uid(request),
        filters=filters or None,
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
    think: bool = False  # 是否让 qwen3 先思考；开了首字要等 8 秒
    session_id: int = None  # 可选：多轮对话的会话 id，不传则单轮
    published_within_hours: int = 0  # 0 = 全部知识；否则只检索近期发布资讯
    space_id: int | None = None  # 可选：只检索指定知识空间（0 = 未分组）
    document_ids: list[int] | None = None  # 可选：只在这几篇文档里检索（SurfSense source scope）


def _chat_filters(payload):
    hours = payload.published_within_hours
    if hours < 0 or hours > 720:
        raise HTTPException(status_code=400, detail="published_within_hours 必须在 0 到 720 之间")
    filters = {}
    if hours:
        filters["published_from"] = (
            datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    space_id = getattr(payload, "space_id", None)
    if space_id is not None:
        if space_id < 0:
            raise HTTPException(status_code=400, detail="space_id 不能为负")
        filters["space_id"] = str(space_id)
    document_ids = getattr(payload, "document_ids", None)
    if document_ids:
        if len(document_ids) > 500:
            raise HTTPException(status_code=400, detail="document_ids 最多 500 个")
        try:
            clean = sorted({int(x) for x in document_ids})
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="document_ids 必须是正整数")
        if any(x < 1 for x in clean):
            raise HTTPException(status_code=400, detail="document_ids 必须是正整数")
        if clean:
            filters["document_ids"] = clean
    return filters or None

# 注册 POST 接口，地址 /chat
@app.post("/chat")
def chat(payload: ChatRequest, request: Request):
    # 判断：去掉首尾空格之后，如果是空字符串
    if not payload.question.strip():
        # 抛出 400 错误（客户端参数错误），附带提示文字
        raise HTTPException(
            status_code=400,
            detail="问题不能为空"
        )

    # 校验 top_k 范围，防止传不合理数字
    if payload.top_k < 1 or payload.top_k > 20:
        raise HTTPException(
            status_code=400,
            detail="top_k 必须在 1 到 20 之间"
        )

    filters = _chat_filters(payload)

    # 调用我们写好的 RAG 问答函数（user_id：只检索当前用户的文档）
    result = answer_question(
        question=payload.question,
        top_k=payload.top_k,
        think=payload.think,
        user_id=_uid(request),
        filters=filters,
    )

    # 直接返回结果，FastAPI 自动转为 JSON
    return result


def _generate_title(session_id, question, answer):
    """后台线程：用 AI 把第一轮问答总结成短标题（≤15 字）。

    失败静默——标题生成是锦上添花，不能因为模型出错影响主流程。
    """
    try:
        from backend.llm import chat_with_llm
        prompt = (
            "用不超过 15 个字概括这段对话的主题。"
            "只输出标题本身，不要引号、不要标点、不要任何解释。\n\n"
            f"用户：{question[:100]}\n助手：{answer[:200]}"
        )
        title = chat_with_llm(prompt).strip()
        title = title.strip('"\'“”‘’《》').strip()
        if title:
            session_store.update_title(session_id, title[:30])
            log.info("会话 %s 标题已生成：%s", session_id, title)
    except Exception as exc:
        log.warning("会话 %s 标题生成失败：%s", session_id, exc)


@app.post("/chat/stream")
def chat_stream(payload: ChatRequest, request: Request):
    """流式问答（SSE），支持多轮对话 + 前端断开后继续后台生成。

    关键设计：生成在独立后台线程里跑，结果先进队列，前端只是「订阅」队列。
    好处：前端断开（新建对话/切换会话/关闭页面）时，后台线程继续把答案
    生成完并存进 messages —— 用户切回该会话能看到完整答案，而不是丢一半。

    先推引用来源，再逐字推回答。前端要用 fetch + ReadableStream 读，
    不能用 EventSource —— 它只支持 GET，而我们需要 POST 传 JSON。
    """
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")
    if payload.top_k < 1 or payload.top_k > 20:
        raise HTTPException(status_code=400, detail="top_k 必须在 1 到 20 之间")
    filters = _chat_filters(payload)

    uid = _uid(request)
    session_id = payload.session_id
    if session_id:
        sess = session_store.get_session(session_id)
        if sess is None or sess.get("user_id") != uid:
            raise HTTPException(status_code=404, detail="会话不存在")
    history = session_store.get_history(session_id) if session_id else []
    # 第一轮 = 历史里还没有 assistant 消息，此时需要生成标题
    is_first_turn = not any(m["role"] == "assistant" for m in history)
    if session_id:
        session_store.add_message(session_id, "user", payload.question)

    event_queue = queue.Queue()
    _END = object()  # 结束哨兵，区别于事件 dict

    def _generate():
        """后台线程：生成事件入队，完成后存库。不依赖前端的连接。"""
        full_answer = []
        last_sources = []
        try:
            for event in answer_question_stream(
                question=payload.question,
                top_k=payload.top_k,
                think=payload.think,
                history=history,
                user_id=uid,
                filters=filters,
            ):
                if event.get("type") == "token":
                    full_answer.append(event.get("text", ""))
                elif event.get("type") == "sources":
                    last_sources = event.get("sources") or []
                event_queue.put(event)
        except Exception as exc:
            event_queue.put({
                "type": "error",
                "message": _internal_error_text("生成回答失败", exc, request),
            })
        finally:
            # 无论前端是否断开、生成是否出错，都把已生成的答案存库
            if session_id and full_answer:
                answer_text = "".join(full_answer)
                session_store.add_message(session_id, "assistant", answer_text,
                                          sources=last_sources)
                if is_first_turn:
                    threading.Thread(
                        target=_generate_title,
                        args=(session_id, payload.question, answer_text),
                        daemon=True,
                    ).start()
            event_queue.put(_END)

    threading.Thread(target=_generate, daemon=True).start()

    def event_stream():
        while True:
            event = event_queue.get()
            if event is _END:
                break
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",   # 关掉 nginx 之类的缓冲
        },
    )


# ==================== AI 技术热点 ====================

@app.get("/sources/health")
def sources_health():
    """每个采集源的配置 + 最近一次抓取结果（这块就是"健康检测"）。"""
    return hotspot.list_source_health()


def _start_crawl(background_tasks):
    """触发一次抓取：有 Redis 队列 → enqueue 给 worker；否则 BackgroundTasks。"""
    from backend import task_queue
    if task_queue.enabled():
        task_queue.enqueue("crawl")
    else:
        background_tasks.add_task(hotspot.crawl_all)


@app.post("/hotspots/refresh")
def refresh_hotspots(background_tasks: BackgroundTasks):
    """手动触发一次抓取：后台跑，立刻返回，前端轮询状态。"""
    current = hotspot.crawl_status()
    if current["running"]:
        return {"status": "running", "started_at": current["started_at"]}
    _start_crawl(background_tasks)
    return {"status": "started"}


@app.get("/hotspots/refresh/status")
def refresh_status():
    """轮询抓取进度。"""
    return hotspot.crawl_status()


@app.get("/hotspots")
def list_hotspots(hours: int = 24, limit: int = 20, offset: int = 0,
                  per_source_cap: int = 0):
    """按时间窗口聚合出热点榜，同一事件的多条记录合并成一条。

    per_source_cap=0 表示用默认规则（每个源最多占 1/3）。
    """
    if hours < 1 or hours > 720:
        raise HTTPException(status_code=400, detail="hours 必须在 1 到 720 之间")
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 100 之间")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset 不能为负")
    if per_source_cap < 0 or per_source_cap > 50:
        raise HTTPException(status_code=400, detail="per_source_cap 必须在 0 到 50 之间")
    res = hotspot.list_hotspots(
        hours=hours,
        limit=limit,
        per_source_cap=per_source_cap or None,
    )
    res["offset"] = offset
    res["hotspots"] = res["hotspots"][offset:offset + limit]
    return res


class IngestRequest(BaseModel):
    """可选：用户手动粘贴的正文。抓不到页面时前端用它补。"""
    text: str = ""


@app.post("/hotspots/items/{item_id}/ingest")
def ingest_hotspot(item_id: int, request: Request, payload: IngestRequest = None):
    """收录一条热点（后台跑，立刻返回，用下方 status 接口轮询）。

    自动抓取失败时，状态会返回 needs_text=true，
    前端弹框让用户粘贴正文，再带上 text 调一次这个接口。
    """
    manual_text = payload.text if payload else ""
    return hotspot.start_ingest(item_id, manual_text=manual_text, user_id=_uid(request))


@app.get("/hotspots/items/{item_id}/ingest/status")
def ingest_hotspot_status(item_id: int):
    """轮询收录进度。"""
    return hotspot.ingest_status(item_id)


@app.get("/briefing/daily")
def daily_briefing(hours: int = 24, limit: int = 15, use_llm: bool = True):
    """生成 AI 行业资讯简报：聚合近期热点 + 可选 LLM 摘要 + Markdown。"""
    from backend import briefing
    if hours < 1 or hours > 720:
        raise HTTPException(status_code=400, detail="hours 必须在 1 到 720 之间")
    if limit < 1 or limit > 50:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 50 之间")
    return briefing.generate_briefing(hours=hours, limit=limit, use_llm=use_llm)


class BriefingSaveIn(BaseModel):
    hours: int = 24
    limit: int = 15
    use_llm: bool = True


@app.post("/briefing/save")
def save_daily_briefing(request: Request, payload: BriefingSaveIn = None):
    """生成并保存简报为知识库文档（同用户同名/同内容去重）。"""
    from backend import briefing
    payload = payload or BriefingSaveIn()
    if payload.hours < 1 or payload.hours > 720:
        raise HTTPException(status_code=400, detail="hours 必须在 1 到 720 之间")
    if payload.limit < 1 or payload.limit > 50:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 50 之间")
    return briefing.save_briefing(
        user_id=_uid(request), hours=payload.hours,
        limit=payload.limit, use_llm=payload.use_llm,
    )


# ==================== 采集源配置（前端可改"抓什么"） ====================

@app.get("/sources/config")
def get_sources_config():
    """完整配置：settings + 所有源。前端设置页读它。"""
    return sources_config.load()


@app.get("/sources/impls")
def get_source_impls():
    """可用的适配器清单 + 每种的新建模板，前端下拉框用。"""
    return {
        "impls": [
            {"impl": name, "label": label, "template": sources_config.template(name)}
            for name, label in sources_config.IMPLS.items()
        ]
    }


@app.post("/sources", dependencies=[Depends(require_admin)])
def create_source(payload: dict):
    """新增一个源。"""
    config = sources_config.load()
    source_id = str(payload.get("id") or "").strip()
    payload["id"] = source_id

    if sources_config.find(config, source_id) is not None:
        raise HTTPException(status_code=409, detail=f"源 id 已存在：{source_id}")

    config.setdefault("sources", []).append(payload)
    try:
        sources_config.save(config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "status": "created", "id": source_id}


@app.put("/sources/{source_id}", dependencies=[Depends(require_admin)])
def update_source(source_id: str, payload: dict):
    """整体更新一个源（启用、权重、关键词、地址都在这里改）。"""
    config = sources_config.load()
    if sources_config.find(config, source_id) is None:
        raise HTTPException(status_code=404, detail=f"源不存在：{source_id}")

    payload["id"] = source_id
    sources_config.upsert(config, payload)
    try:
        sources_config.save(config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "status": "updated", "id": source_id}


@app.delete("/sources/{source_id}", dependencies=[Depends(require_admin)])
def remove_source(source_id: str):
    """删除一个源（配置里删掉，历史 items 不动）。"""
    config = sources_config.load()
    if not sources_config.delete(config, source_id):
        raise HTTPException(status_code=404, detail=f"源不存在：{source_id}")
    if not config.get("sources"):
        raise HTTPException(status_code=400, detail="至少要保留一个源")
    try:
        sources_config.save(config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "status": "deleted", "id": source_id}


# ==================== 定时调度 ====================

@app.get("/scheduler")
def get_scheduler():
    """定时抓取的开关、间隔、上次/下次运行时间。"""
    return scheduler.get_state()


@app.put("/scheduler", dependencies=[Depends(require_admin)])
def update_scheduler(payload: dict):
    """改开关或间隔，最多 20 秒生效。"""
    try:
        return scheduler.update_settings(
            enabled=payload.get("enabled"),
            interval_minutes=payload.get("interval_minutes"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/scheduler/run-now", dependencies=[Depends(require_admin)])
def scheduler_run_now(background_tasks: BackgroundTasks):
    """立刻抓一次（不改变定时节奏）。"""
    current = hotspot.crawl_status()
    if current["running"]:
        return {"status": "running", "started_at": current["started_at"]}
    _start_crawl(background_tasks)
    return {"status": "started"}


# ==================== 会话（多轮对话） ====================

@app.get("/sessions")
def list_sessions(request: Request, limit: int = 50, offset: int = 0):
    """会话列表：前端侧边栏显示历史对话（只看当前用户的）。"""
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 500 之间")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset 不能为负")
    uid = _uid(request)
    return {"sessions": session_store.list_sessions(user_id=uid, limit=limit, offset=offset),
            "total": session_store.count_sessions(user_id=uid)}


@app.post("/sessions")
def new_session(request: Request, payload: dict = None):
    """新建一个会话，返回 id。前端开始多轮前调一次。"""
    title = (payload or {}).get("title")
    session_id = session_store.create_session(title=title, user_id=_uid(request))
    return {"id": session_id, "title": title}


@app.delete("/sessions/{session_id}")
def remove_session(session_id: int, request: Request):
    """删除会话（含消息）。只能删自己的。"""
    if not session_store.delete_session(session_id, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True, "deleted": session_id}


class SessionRenameIn(BaseModel):
    title: str = ""


MAX_SESSION_TITLE_LEN = 60


@app.patch("/sessions/{session_id}")
def rename_session(session_id: int, payload: SessionRenameIn, request: Request):
    """重命名会话标题（仅本人，去首尾/合并空白，1..60 字）。"""
    sess = session_store.get_session(session_id)
    if sess is None or sess.get("user_id") != _uid(request):
        raise HTTPException(status_code=404, detail="会话不存在")
    title = " ".join((payload.title or "").split()).strip()
    if not title:
        raise HTTPException(status_code=400, detail="会话标题不能为空")
    if len(title) > MAX_SESSION_TITLE_LEN:
        raise HTTPException(
            status_code=400,
            detail=f"会话标题不能超过 {MAX_SESSION_TITLE_LEN} 个字符",
        )
    session_store.update_title(session_id, title)
    return {"ok": True, "id": session_id, "title": title}


@app.get("/sessions/{session_id}/messages")
def session_messages(session_id: int, request: Request):
    """某会话的消息历史（前端恢复上下文用）。"""
    sess = session_store.get_session(session_id)
    if sess is None or sess.get("user_id") != _uid(request):
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"messages": session_store.get_history(session_id, limit=1000)}


@app.get("/sessions/{session_id}/export")
def export_session(session_id: int, request: Request, format: str = "markdown"):
    """导出单个会话（Markdown 或 JSON，含消息与引用来源）。仅本人可导出。"""
    sess = session_store.get_session(session_id)
    if sess is None or sess.get("user_id") != _uid(request):
        raise HTTPException(status_code=404, detail="会话不存在")
    fmt = (format or "markdown").strip().lower()
    if fmt not in ("markdown", "md", "json"):
        raise HTTPException(status_code=400, detail="format 只支持 markdown 或 json")

    messages = session_store.get_history(session_id, limit=1000)
    title = sess.get("title") or f"对话 {session_id}"
    exported_at = datetime.now(timezone.utc).isoformat()

    if fmt == "json":
        payload = {
            "id": session_id,
            "title": title,
            "created_at": str(sess.get("created_at") or ""),
            "exported_at": exported_at,
            "message_count": len(messages),
            "messages": [
                {
                    "role": msg.get("role") or "",
                    "content": msg.get("content") or "",
                    "sources": msg.get("sources") or [],
                }
                for msg in messages
            ],
        }
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="session-{session_id}.json"'},
        )

    role_labels = {"user": "用户", "assistant": "助手"}
    lines = [
        f"# 会话：{title}",
        "",
        f"- 会话 ID：{session_id}",
        f"- 导出时间：{exported_at}",
        f"- 消息数：{len(messages)}",
        "",
        "---",
        "",
    ]
    for msg in messages:
        role = msg.get("role") or ""
        lines.append(f"## {role_labels.get(role, role)}")
        lines.append("")
        content = (msg.get("content") or "").strip()
        lines.append(content if content else "（空消息）")
        lines.append("")
        sources = msg.get("sources") or []
        if role == "assistant" and isinstance(sources, list) and sources:
            lines.append("### 引用来源")
            lines.append("")
            for idx, src in enumerate(sources, 1):
                if isinstance(src, dict):
                    if src.get("title") or src.get("filename"):
                        src_title = src.get("title") or src.get("filename")
                    elif src.get("document_id") is not None:
                        src_title = f"文档 #{src.get('document_id')}"
                    else:
                        src_title = "来源片段"
                    lines.append(f"{idx}. {src_title}")
                    meta = []
                    if src.get("document_id") is not None:
                        meta.append(f"文档 ID {src.get('document_id')}")
                    score = (src.get("similarity")
                             if src.get("similarity") is not None else src.get("score"))
                    if score is not None:
                        try:
                            meta.append(f"相似度 {float(score):.4f}")
                        except (TypeError, ValueError):
                            meta.append(f"相似度 {score}")
                    link = src.get("source_url") or src.get("url")
                    if link:
                        meta.append(str(link))
                    if meta:
                        lines.append("   - " + " · ".join(meta))
                    snippet = str(src.get("content") or "").strip()
                    if snippet:
                        lines.append("   > " + snippet.replace("\r\n", "\n").replace("\n", "\n   > ")[:600])
                elif isinstance(src, str) and src.strip():
                    lines.append(f"{idx}. {src.strip()[:300]}")
            lines.append("")
    return Response(
        content="\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="session-{session_id}.md"'},
    )


# ==================== Agent（ReAct 工具调用） ====================

class LearnRequest(BaseModel):
    topic: str
    level: str = "beginner"
    top_k: int = 3


class LearnAttemptRequest(BaseModel):
    topic: str
    level: str = "beginner"
    question: str
    selected_index: int
    answer_index: int


@app.post("/learn")
def learn(payload: LearnRequest, request: Request):
    """基于知识库生成分级学习讲解和自测题。"""
    if not payload.topic.strip():
        raise HTTPException(status_code=400, detail="学习主题不能为空")
    if payload.level not in ("beginner", "intermediate", "advanced"):
        raise HTTPException(status_code=400, detail="level 必须是 beginner / intermediate / advanced")
    if payload.top_k < 1 or payload.top_k > 10:
        raise HTTPException(status_code=400, detail="top_k 必须在 1 到 10 之间")
    from backend import learning
    try:
        return learning.build_lesson(payload.topic, level=payload.level,
                                     top_k=payload.top_k, user_id=_uid(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/learn/attempts")
def learn_attempt(payload: LearnAttemptRequest, request: Request):
    """保存一次自测作答。correct 由后端比较 selected_index 与 answer_index 得出。"""
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="题目不能为空")
    if payload.selected_index < 0 or payload.answer_index < 0:
        raise HTTPException(status_code=400, detail="选项索引不能为负")
    from backend import learning
    correct = payload.selected_index == payload.answer_index
    attempt_id = learning.record_attempt(
        _uid(request), payload.topic, payload.level, payload.question,
        payload.selected_index, payload.answer_index, correct,
    )
    return {"id": attempt_id, "correct": correct}


@app.get("/learn/attempts")
def learn_attempts(request: Request, limit: int = 20):
    """学习记录与掌握度统计（当前用户）。"""
    from backend import learning
    if limit < 0 or limit > 200:
        raise HTTPException(status_code=400, detail="limit 必须在 0 到 200 之间")
    return {
        "attempts": learning.list_attempts(user_id=_uid(request), limit=limit),
        "mastery": learning.mastery(user_id=_uid(request)),
    }


@app.get("/learn/review")
def learn_review(request: Request):
    """基于掌握度的复习建议：按主题正确率排序，给出建议难度。"""
    from backend import learning
    return learning.review_plan(user_id=_uid(request))


@app.get("/learn/reminders")
def learn_reminders(request: Request):
    """学习提醒：薄弱/样本不足/久未复习主题 + 未完成学习计划（规则驱动）。"""
    from backend import learning
    return learning.reminders(user_id=_uid(request))


@app.post("/learn/reminders/notify")
def learn_reminders_notify(request: Request):
    """把当前用户的学习提醒写入站内通知（同一天不重复发送）。"""
    from backend import learning
    created = learning.notify_due_reminders(user_id=_uid(request))
    return {"notified": created}


@app.get("/learn/levels")
def learn_levels():
    """各难度的讲解策略（面向谁/深度/术语/长度），供前端提示与评测使用。"""
    from backend import learning
    return {"levels": [learning.level_guide(level) for level in learning.LEVELS]}


class LearnPlanRequest(BaseModel):
    topic: str
    level: str = "beginner"
    top_k: int = 3
    save: bool = True


@app.post("/learn/plan")
def learn_plan(payload: LearnPlanRequest, request: Request):
    """生成循序渐进的学习计划；成功后保存到 learning_plans。"""
    if not payload.topic.strip():
        raise HTTPException(status_code=400, detail="学习主题不能为空")
    if payload.level not in ("beginner", "intermediate", "advanced"):
        raise HTTPException(status_code=400, detail="level 必须是 beginner / intermediate / advanced")
    if payload.top_k < 1 or payload.top_k > 10:
        raise HTTPException(status_code=400, detail="top_k 必须在 1 到 10 之间")
    from backend import learning
    plan = learning.build_plan(payload.topic, level=payload.level,
                               top_k=payload.top_k, user_id=_uid(request))
    if payload.save and not plan.get("error"):
        plan["id"] = learning.save_plan(
            _uid(request), plan["topic"], plan["level"], plan["title"], plan["goal"],
            plan["steps"], plan.get("sources"),
        )
    return plan


class LearnProjectRequest(BaseModel):
    topic: str
    level: str = "beginner"
    top_k: int = 3


@app.post("/learn/project")
def learn_project(payload: LearnProjectRequest, request: Request):
    """基于知识库生成项目实战任务（标题/目标/场景/产物/分步任务与验收/整体验收）。"""
    if not payload.topic.strip():
        raise HTTPException(status_code=400, detail="学习主题不能为空")
    if payload.level not in ("beginner", "intermediate", "advanced"):
        raise HTTPException(status_code=400, detail="level 必须是 beginner / intermediate / advanced")
    if payload.top_k < 1 or payload.top_k > 10:
        raise HTTPException(status_code=400, detail="top_k 必须在 1 到 10 之间")
    from backend import learning
    return learning.build_project(payload.topic, level=payload.level,
                                  top_k=payload.top_k, user_id=_uid(request))


@app.get("/learn/report")
def learn_report(request: Request, format: str = "json"):
    """学习报告：format=json 返回结构化数据，format=markdown 返回可下载的 Markdown。"""
    if format not in ("json", "markdown"):
        raise HTTPException(status_code=400, detail="format 必须是 json 或 markdown")
    from backend import learning
    report = learning.build_report(user_id=_uid(request))
    if format == "markdown":
        return Response(
            content=learning.report_markdown(report),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="learning-report.md"'},
        )
    return report


@app.get("/learn/plans")
def learn_plans(request: Request, limit: int = 10):
    """最近保存的学习计划（含步骤）。"""
    from backend import learning
    if limit < 0 or limit > 50:
        raise HTTPException(status_code=400, detail="limit 必须在 0 到 50 之间")
    return {"plans": learning.list_plans(user_id=_uid(request), limit=limit)}


@app.get("/learn/plans/{plan_id}")
def learn_plan_detail(plan_id: int, request: Request):
    """一个学习计划（含完成进度）。"""
    from backend import learning
    plan = learning.get_plan(plan_id, user_id=_uid(request))
    if plan is None:
        raise HTTPException(status_code=404, detail="学习计划不存在")
    return plan


class LearnPlanProgressRequest(BaseModel):
    completed_steps: list[int] = []


@app.put("/learn/plans/{plan_id}/progress")
def learn_plan_progress(plan_id: int, payload: LearnPlanProgressRequest, request: Request):
    """更新学习计划进度：传入已完成的步骤下标列表。"""
    from backend import learning
    plan = learning.set_plan_progress(plan_id, payload.completed_steps, user_id=_uid(request))
    if plan is None:
        raise HTTPException(status_code=404, detail="学习计划不存在")
    return plan


@app.delete("/learn/plans/{plan_id}")
def learn_plan_delete(plan_id: int, request: Request):
    """删除学习计划。"""
    from backend import learning
    if not learning.delete_plan(plan_id, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="学习计划不存在")
    return {"ok": True, "deleted": plan_id}


class AgentRequest(BaseModel):
    question: str
    session_id: int = None
    max_steps: int = 5
    with_plan: bool = False
    role: str = "auto"
    collaborate: bool = False
    collab_parallel: bool = False
    collab_timeout: int | None = None
    space_id: int | None = None  # 可选：只在指定知识空间检索（0 = 未分组，None = 全部）


@app.post("/agent")
def run_agent(payload: AgentRequest, request: Request):
    """手写 ReAct Agent：模型自己决定调 search_kb / fetch_url / summarize。

    一次性返回（不流式），带 steps 轨迹方便调试/展示。
    """
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")
    if payload.max_steps < 1 or payload.max_steps > 10:
        raise HTTPException(status_code=400, detail="max_steps 必须在 1 到 10 之间")
    if payload.collab_timeout is not None and (
            payload.collab_timeout < 1 or payload.collab_timeout > 600):
        raise HTTPException(status_code=400, detail="collab_timeout 必须在 1 到 600 秒之间")
    if payload.space_id is not None and payload.space_id < 0:
        raise HTTPException(status_code=400, detail="space_id 不能为负")

    from backend import agent, agent_runs
    import time as _time

    if payload.role not in ("auto", *agent.ROLE_LABELS):
        raise HTTPException(status_code=400, detail="未知的 Agent 角色")
    role_hint = "multi" if payload.collaborate else agent.resolve_role(payload.role, payload.question)

    uid = _uid(request)
    session_id = payload.session_id
    is_first_turn = False
    if session_id:
        sess = session_store.get_session(session_id)
        if sess is None or sess.get("user_id") != uid:
            raise HTTPException(status_code=404, detail="会话不存在")
        history = session_store.get_history(session_id)
        is_first_turn = not any(m["role"] == "assistant" for m in history)
        # 先存用户问题，再取历史会把它也算进去；所以顺序是：取历史 → 存问题
        session_store.add_message(session_id, "user", payload.question)
    else:
        history = None
    # 历史转成 messages 格式（不含本轮问题）
    messages = (
        [{"role": m["role"], "content": m["content"]} for m in history]
        if history else None
    )

    started = _time.perf_counter()
    try:
        if payload.collaborate:
            from backend import collab
            collab_kwargs = {"user_id": uid, "max_steps": payload.max_steps,
                             "history": messages}
            if payload.collab_parallel:
                collab_kwargs["parallel"] = True
            if payload.collab_timeout is not None:
                collab_kwargs["timeout"] = payload.collab_timeout
            if payload.space_id is not None:
                collab_kwargs["space_id"] = payload.space_id
            result = collab.run_collab(payload.question, **collab_kwargs)
        else:
            kwargs = {"max_steps": payload.max_steps, "history": messages, "user_id": uid,
                      "role": payload.role}
            if payload.with_plan:
                kwargs["with_plan"] = True
            if payload.space_id is not None:
                kwargs["space_id"] = payload.space_id
            result = agent.run_agent(payload.question, **kwargs)
    except Exception as exc:
        elapsed_ms = int((_time.perf_counter() - started) * 1000)
        agent_runs.record_run(
            user_id=uid, question=payload.question, answer="", steps=[],
            status="error", error=f"{type(exc).__name__}: {exc}",
            max_steps=payload.max_steps, elapsed_ms=elapsed_ms, role=role_hint,
        )
        raise _internal_error("Agent 运行失败", exc, request)
    elapsed_ms = int((_time.perf_counter() - started) * 1000)
    run_id = agent_runs.record_run(
        user_id=uid,
        question=payload.question,
        answer=result.get("answer", ""),
        steps=result.get("steps", []),
        status=result.get("status", "ok"),
        error=result.get("error", ""),
        max_steps=payload.max_steps,
        elapsed_ms=elapsed_ms,
        role=result.get("role", role_hint),
    )
    # 多轮记忆：只有正常完成的回答才写回会话，避免失败兜底文案污染后续上下文
    if session_id and result.get("status", "ok") == "ok" and result.get("answer"):
        session_store.add_message(session_id, "assistant", result["answer"])
        if is_first_turn:
            threading.Thread(
                target=_generate_title,
                args=(session_id, payload.question, result["answer"]),
                daemon=True,
            ).start()
    result["run_id"] = run_id
    checkpoint = result.pop("_checkpoint", None)
    if result.get("status") == "pending_approval" and checkpoint is not None:
        from backend import agent_approvals
        pending = result.get("pending") or {}
        result["approval_id"] = agent_approvals.create_approval(
            uid, pending.get("tool", ""), pending.get("args") or {}, checkpoint,
            preview=pending.get("preview") or "", session_id=session_id)
    return result


@app.get("/agent/runs")
def list_agent_runs(request: Request, limit: int = 20, offset: int = 0,
                    status: str = "", role: str = ""):
    """Agent 运行历史（新的在前）；limit=0 返回全部；可按状态/角色筛选。"""
    from backend import agent, agent_runs
    if limit < 0 or offset < 0:
        raise HTTPException(status_code=400, detail="limit / offset 不能为负")
    if limit > 100:
        raise HTTPException(status_code=400, detail="limit 最大 100")
    status = (status or "").strip()
    role = (role or "").strip()
    if status and status not in ("ok", "error", "max_steps", "pending_approval"):
        raise HTTPException(status_code=400, detail="status 不支持")
    allowed_roles = (set(agent.ROLE_LABELS) - {"auto"}) | {"multi"}
    if role and role not in allowed_roles:
        raise HTTPException(status_code=400, detail="role 不支持")
    runs, total = agent_runs.list_runs(
        user_id=_uid(request), limit=limit, offset=offset,
        status=status or None, role=role or None)
    return {"total": total, "runs": runs}


@app.get("/agent/runs/stats")
def agent_run_stats(request: Request):
    """Agent 运行评估：总运行数、成功率、平均耗时、平均步骤数（当前用户）。"""
    from backend import agent_runs
    return agent_runs.stats(user_id=_uid(request))


@app.get("/agent/runs/{run_id}")
def get_agent_run(run_id: int, request: Request):
    """一次 Agent 运行的完整记录（含 steps 轨迹）。"""
    from backend import agent_runs
    run = agent_runs.get_run(run_id, user_id=_uid(request))
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    return run


class AgentContinueRequest(BaseModel):
    question: str = ""
    max_steps: int = 5
    with_plan: bool = False
    role: str = "auto"
    collaborate: bool = False
    collab_parallel: bool = False
    collab_timeout: int | None = None
    space_id: int | None = None


@app.post("/agent/runs/{run_id}/continue")
def continue_agent_run(run_id: int, payload: AgentContinueRequest, request: Request):
    """基于一条历史运行继续执行：把上一轮任务、步骤与结论作为上下文再跑一次。"""
    if payload.max_steps < 1 or payload.max_steps > 10:
        raise HTTPException(status_code=400, detail="max_steps 必须在 1 到 10 之间")
    if payload.collab_timeout is not None and (
            payload.collab_timeout < 1 or payload.collab_timeout > 600):
        raise HTTPException(status_code=400, detail="collab_timeout 必须在 1 到 600 秒之间")
    if payload.space_id is not None and payload.space_id < 0:
        raise HTTPException(status_code=400, detail="space_id 不能为负")

    from backend import agent, agent_runs
    import time as _time

    if payload.role not in ("auto", *agent.ROLE_LABELS):
        raise HTTPException(status_code=400, detail="未知的 Agent 角色")
    role_hint = "multi" if payload.collaborate else agent.resolve_role(payload.role, payload.question or "")

    uid = _uid(request)
    run = agent_runs.get_run(run_id, user_id=uid)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")

    question = (payload.question or "").strip() or "请基于以上进展继续完成原任务，并给出最终答案。"
    history = agent.build_resume_history(run)

    started = _time.perf_counter()
    try:
        if payload.collaborate:
            from backend import collab
            collab_kwargs = {"user_id": uid, "max_steps": payload.max_steps,
                             "history": history}
            if payload.collab_parallel:
                collab_kwargs["parallel"] = True
            if payload.collab_timeout is not None:
                collab_kwargs["timeout"] = payload.collab_timeout
            if payload.space_id is not None:
                collab_kwargs["space_id"] = payload.space_id
            result = collab.run_collab(question, **collab_kwargs)
        else:
            kwargs = {"max_steps": payload.max_steps, "history": history, "user_id": uid,
                      "role": payload.role}
            if payload.with_plan:
                kwargs["with_plan"] = True
            if payload.space_id is not None:
                kwargs["space_id"] = payload.space_id
            result = agent.run_agent(question, **kwargs)
    except Exception as exc:
        elapsed_ms = int((_time.perf_counter() - started) * 1000)
        agent_runs.record_run(
            user_id=uid, question=question, answer="", steps=[],
            status="error", error=f"{type(exc).__name__}: {exc}",
            max_steps=payload.max_steps, elapsed_ms=elapsed_ms, role=role_hint,
        )
        raise _internal_error("Agent 运行失败", exc, request)

    elapsed_ms = int((_time.perf_counter() - started) * 1000)
    new_id = agent_runs.record_run(
        user_id=uid,
        question=question,
        answer=result.get("answer", ""),
        steps=result.get("steps", []),
        status=result.get("status", "ok"),
        error=result.get("error", ""),
        max_steps=payload.max_steps,
        elapsed_ms=elapsed_ms,
        role=result.get("role", role_hint),
    )
    result["run_id"] = new_id
    result["resumed_from"] = run_id
    checkpoint = result.pop("_checkpoint", None)
    if result.get("status") == "pending_approval" and checkpoint is not None:
        from backend import agent_approvals
        pending = result.get("pending") or {}
        result["approval_id"] = agent_approvals.create_approval(
            uid, pending.get("tool", ""), pending.get("args") or {}, checkpoint,
            preview=pending.get("preview") or "")
    return result


class AgentApprovalCleanupIn(BaseModel):
    keep_days: int | None = None


@app.get("/agent/approvals")
def list_agent_approvals(request: Request, status: str = "", limit: int = 20,
                         offset: int = 0):
    """当前用户的审批记录列表（新的在前，不含内部检查点）；可按状态筛选。"""
    from backend import agent_approvals
    status = (status or "").strip()
    if status and status not in agent_approvals.APPROVAL_STATUSES:
        raise HTTPException(status_code=400, detail="status 只能是 pending/approved/rejected/expired")
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 100 之间")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset 不能为负")
    items, total = agent_approvals.list_approvals(
        user_id=_uid(request), status=status or None, limit=limit, offset=offset)
    return {"total": total, "approvals": items}


@app.post("/agent/approvals/cleanup")
def cleanup_agent_approvals(payload: AgentApprovalCleanupIn, request: Request):
    """清理当前用户过期审批：pending 超期标记 expired，已处理超期删除。

    keep_days 不传时使用 MKAI_APPROVAL_TTL_DAYS（默认 7）。
    """
    from backend import agent_approvals
    keep_days = payload.keep_days if payload.keep_days is not None else agent_approvals.approval_ttl_days()
    if keep_days < 1 or keep_days > 365:
        raise HTTPException(status_code=400, detail="keep_days 必须在 1 到 365 之间")
    return agent_approvals.cleanup_approvals(
        keep_days=keep_days, user_id=_uid(request))


class AgentApprovalIn(BaseModel):
    approved: bool


@app.get("/agent/approvals/{approval_id}")
def get_agent_approval(approval_id: int, request: Request):
    """查看一条待确认/已处理的审批记录（含人类可读预览，不含内部检查点）。"""
    from backend import agent_approvals
    approval = agent_approvals.get_approval(approval_id, user_id=_uid(request))
    if approval is None:
        raise HTTPException(status_code=404, detail="待确认记录不存在")
    return {key: approval.get(key) for key in
            ("id", "tool", "args", "preview", "session_id", "status",
             "created_at", "decided_at")}


@app.post("/agent/approvals/{approval_id}")
def decide_agent_approval(approval_id: int, payload: AgentApprovalIn, request: Request):
    """确认或拒绝挂起的工具调用，并从检查点继续执行 Agent。"""
    from backend import agent, agent_approvals, agent_runs
    import time as _time

    uid = _uid(request)
    approval = agent_approvals.get_approval(approval_id, user_id=uid)
    if approval is None:
        raise HTTPException(status_code=404, detail="待确认记录不存在")
    if approval["status"] != "pending":
        raise HTTPException(status_code=409, detail="该确认已处理")
    new_status = "approved" if payload.approved else "rejected"
    if not agent_approvals.decide_approval(approval_id, new_status):
        latest = agent_approvals.get_approval(approval_id, user_id=uid)
        if latest is not None and latest.get("status") == "expired":
            raise HTTPException(status_code=409, detail="该确认已过期，请重新发起")
        raise HTTPException(status_code=409, detail="该确认已处理")

    checkpoint = approval.get("state") or {}
    started = _time.perf_counter()
    try:
        if checkpoint.get("mode") == "collab":
            from backend import collab
            result = collab.resume_collab_with_approval(
                checkpoint, payload.approved, user_id=uid)
        else:
            result = agent.resume_agent_with_approval(checkpoint, payload.approved, user_id=uid)
    except Exception as exc:
        elapsed_ms = int((_time.perf_counter() - started) * 1000)
        agent_runs.record_run(
            user_id=uid, question=checkpoint.get("question") or "", answer="", steps=[],
            status="error", error=f"{type(exc).__name__}: {exc}",
            max_steps=int(checkpoint.get("max_steps") or 5), elapsed_ms=elapsed_ms,
            role=checkpoint.get("role") or "general",
        )
        raise _internal_error("Agent 继续执行失败", exc, request)

    elapsed_ms = int((_time.perf_counter() - started) * 1000)
    run_id = agent_runs.record_run(
        user_id=uid,
        question=checkpoint.get("question") or "",
        answer=result.get("answer", ""),
        steps=result.get("steps", []),
        status=result.get("status", "ok"),
        error=result.get("error", ""),
        max_steps=int(checkpoint.get("max_steps") or 5),
        elapsed_ms=elapsed_ms,
        role=result.get("role", checkpoint.get("role") or "general"),
    )
    result["run_id"] = run_id
    result["decided_approval_id"] = approval_id
    result["approved"] = bool(payload.approved)
    result["decided_approval"] = {
        "id": approval_id,
        "tool": approval.get("tool", ""),
        "preview": approval.get("preview", ""),
        "approved": bool(payload.approved),
    }
    # 会话闭环：原请求带 session_id 时，把批准/拒绝后得到的最终回答写回会话
    session_id = int(approval.get("session_id") or 0)
    if session_id and result.get("status", "ok") == "ok" and result.get("answer"):
        sess = session_store.get_session(session_id)
        if sess is not None and sess.get("user_id") == uid:
            history = session_store.get_history(session_id)
            is_first_turn = not any(m["role"] == "assistant" for m in history)
            session_store.add_message(session_id, "assistant", result["answer"])
            if is_first_turn:
                threading.Thread(
                    target=_generate_title,
                    args=(session_id, checkpoint.get("question") or "", result["answer"]),
                    daemon=True,
                ).start()
    checkpoint_new = result.pop("_checkpoint", None)
    if result.get("status") == "pending_approval" and checkpoint_new is not None:
        pending = result.get("pending") or {}
        result["approval_id"] = agent_approvals.create_approval(
            uid, pending.get("tool", ""), pending.get("args") or {}, checkpoint_new,
            preview=pending.get("preview") or "", session_id=session_id)
    return result


# ==================== MCP（外部工具） ====================

@app.get("/mcp/servers")
def mcp_servers():
    """MCP server 配置列表（data/mcp_servers.json）。"""
    from backend import mcp_client
    return {"servers": mcp_client.load_config()}


@app.get("/mcp/tools")
def mcp_tools():
    """当前能用的 MCP 工具（连各 server 列出来）。"""
    from backend import mcp_client
    tools = mcp_client.list_all_tools()
    return {"total": len(tools), "tools": tools}


@app.post("/mcp/refresh")
def mcp_refresh():
    """重新拉一遍 MCP 工具表（agent.MCP_TOOLS）。"""
    from backend import agent
    n = agent.refresh_mcp_tools()
    return {"tools": n, "names": list(agent.MCP_TOOLS)}


def _invalidate_mcp_cache():
    """MCP server 配置变了 → 让 Agent 下次运行重新拉工具表。"""
    from backend import agent
    agent._mcp_loaded = False


class McpServerIn(BaseModel):
    name: str = ""
    command: str = ""
    args: list[str] = []
    cwd: str = ""
    enabled: bool = True


def _mcp_normalize(payload):
    """把请求体整理成 mcp_client 认的 server 配置 dict。"""
    name = (payload.name or "").strip()
    command = (payload.command or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name 不能为空")
    if not command:
        raise HTTPException(status_code=400, detail="command 不能为空")
    return {"name": name, "command": command,
            "args": [str(a) for a in (payload.args or [])],
            "cwd": (payload.cwd or "").strip(),
            "enabled": bool(payload.enabled)}


@app.post("/mcp/servers")
def mcp_add_server(payload: McpServerIn):
    """新增一个外部 MCP server（写 data/mcp_servers.json）。"""
    from backend import mcp_client
    servers = mcp_client.load_config()
    server = _mcp_normalize(payload)
    if any(s.get("name") == server["name"] for s in servers):
        raise HTTPException(status_code=409, detail=f"MCP server 已存在：{server['name']}")
    servers.append(server)
    mcp_client.save_config(servers)
    _invalidate_mcp_cache()
    return {"ok": True, "servers": servers}


@app.put("/mcp/servers/{name}")
def mcp_update_server(name: str, payload: McpServerIn):
    """更新一个 MCP server（启停 / 命令 / 参数）。"""
    from backend import mcp_client
    servers = mcp_client.load_config()
    for i, s in enumerate(servers):
        if s.get("name") == name:
            updated = _mcp_normalize(payload)
            updated["name"] = name
            servers[i] = updated
            mcp_client.save_config(servers)
            _invalidate_mcp_cache()
            return {"ok": True, "servers": servers}
    raise HTTPException(status_code=404, detail=f"MCP server 不存在：{name}")


@app.delete("/mcp/servers/{name}")
def mcp_delete_server(name: str):
    """删除一个 MCP server。"""
    from backend import mcp_client
    servers = mcp_client.load_config()
    remain = [s for s in servers if s.get("name") != name]
    if len(remain) == len(servers):
        raise HTTPException(status_code=404, detail=f"MCP server 不存在：{name}")
    mcp_client.save_config(remain)
    _invalidate_mcp_cache()
    return {"ok": True, "servers": remain}


@app.get("/mcp/logs")
def get_mcp_logs(limit: int = 50, kind: str = ""):
    """MCP Server 最近调用日志（外部 AI 客户端调用工具/资源/提示词）。"""
    from backend import mcp_audit
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 200 之间")
    if kind and kind not in ("tool", "resource", "prompt"):
        raise HTTPException(status_code=400, detail="kind 必须是 tool / resource / prompt")
    logs = mcp_audit.list_calls(limit=limit, kind=kind or None)
    return {"total": len(logs), "logs": logs}


@app.get("/mcp/logs/stats")
def get_mcp_log_stats():
    """MCP Server 调用统计：总数、成功率、按工具/资源/提示词聚合。"""
    from backend import mcp_audit
    return mcp_audit.stats()


# ==================== 数据导出 / 备份 ====================

@app.get("/export")
def export_all(request: Request, space_id: int | None = None):
    """导出当前用户的知识库为 JSON（备份 / 迁移用）。space_id 可选：只导某空间（0=未分组）。"""
    from backend import export_data
    if space_id is not None and space_id < 0:
        raise HTTPException(status_code=400, detail="space_id 不能为负")
    return export_data.export_json(user_id=_uid(request), space_id=space_id)


@app.get("/export/markdown")
def export_markdown(request: Request, space_id: int | None = None):
    """导出当前用户的知识库为 Markdown。space_id 可选：只导某空间（0=未分组）。"""
    from fastapi.responses import PlainTextResponse
    from backend import export_data

    if space_id is not None and space_id < 0:
        raise HTTPException(status_code=400, detail="space_id 不能为负")
    md = export_data.export_markdown(user_id=_uid(request), space_id=space_id)
    return PlainTextResponse(
        md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="myknowledgeai-export.md"'},
    )


# ==================== 视频源（yt-dlp 字幕） ====================

class VideoRequest(BaseModel):
    url: str


@app.post("/videos/ingest")
def video_ingest(payload: VideoRequest, request: Request):
    """用 yt-dlp 抓视频字幕 → 带时间戳的文档 → 切片向量 → 笔记。

    同步接口（yt-dlp 可能慢/可能被墙）。也可以上传 .srt/.vtt 文件走
    /documents/upload 作为兜底。
    """
    from backend import video_source

    url = (payload.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="视频 URL 不能为空")

    try:
        data = video_source.fetch_subtitles(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise _internal_error("抓取视频字幕失败", exc, request, status_code=400)

    text = (data.get("text") or "").strip()
    title = (data.get("title") or "视频").strip()
    if not text:
        raise HTTPException(status_code=400, detail="没抓到字幕内容")

    with get_connection() as conn:
        cursor = conn.execute(
            "INSERT INTO documents (filename, content, source_url, title, user_id, enrich) VALUES (?, ?, ?, ?, ?, 'pending')",
            (title[:100], text, url, title, _uid(request)),
        )
        document_id = cursor.lastrowid

    total_chunks = save_document_chunks(document_id, text)

    # 内容理解 Agent：后台生成笔记 + 主线判定（视频也走同一套）
    from backend import ingest_pipeline
    ingest_pipeline.start_analyze(document_id, title, text, _uid(request))

    return {
        "document_id": document_id,
        "title": title,
        "language": data.get("language"),
        "total_chunks": total_chunks,
        "note": False,          # 笔记后台生成，前端轮询 /documents/{id}/enrich
    }


# ==================== 联网搜索 ====================

@app.get("/web/search")
def web_search_api(q: str, top_k: int = 5):
    """联网搜索（DuckDuckGo HTML，不需要 key）。网络不通 → results=[]。"""
    if not q.strip():
        raise HTTPException(status_code=400, detail="q 不能为空")
    if top_k < 1 or top_k > 20:
        raise HTTPException(status_code=400, detail="top_k 必须在 1 到 20 之间")
    from backend import web_search
    results = web_search.search(q, top_k=top_k)
    return {"query": q, "total": len(results), "results": results}


# ==================== 自动化（定时研究） ====================

class AutomationIn(BaseModel):
    query: str = ""
    interval_minutes: int = 1440
    kind: str = "qa"
    hours: int = 24
    save_to_kb: bool = False


@app.get("/automations")
def api_list_automations(request: Request, limit: int = 0, offset: int = 0):
    from backend import automations
    if limit < 0 or limit > 500:
        raise HTTPException(status_code=400, detail="limit 必须在 0 到 500 之间（0=全部）")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset 不能为负")
    return {"automations": automations.list_automations(user_id=_uid(request),
                                                        limit=limit, offset=offset)}


@app.post("/automations")
def api_create_automation(payload: AutomationIn, request: Request):
    kind = (payload.kind or "qa").strip()
    if kind not in ("qa", "briefing", "agent"):
        raise HTTPException(status_code=400, detail="kind 只能是 qa、briefing 或 agent")
    if payload.interval_minutes < 1 or payload.interval_minutes > 43200:
        raise HTTPException(status_code=400, detail="interval_minutes 必须在 1 到 43200 之间")
    if kind == "briefing" and (payload.hours < 1 or payload.hours > 720):
        raise HTTPException(status_code=400, detail="hours 必须在 1 到 720 之间")
    query = payload.query.strip()
    if kind in ("qa", "agent") and not query:
        raise HTTPException(status_code=400, detail="query 不能为空")
    if kind == "briefing" and not query:
        query = f"AI 行业简报（近 {payload.hours} 小时）"
    from backend import automations
    aid = automations.create_automation(
        _uid(request), query, payload.interval_minutes,
        kind=kind, hours=payload.hours, save_to_kb=payload.save_to_kb,
    )
    return {"id": aid, "query": query,
            "interval_minutes": payload.interval_minutes,
            "kind": kind, "hours": payload.hours,
            "save_to_kb": bool(payload.save_to_kb)}


class AutomationPatch(BaseModel):
    query: str | None = None
    interval_minutes: int | None = None
    enabled: bool | None = None
    hours: int | None = None
    save_to_kb: bool | None = None


@app.patch("/automations/{aid}")
def api_update_automation(aid: int, payload: AutomationPatch, request: Request):
    """部分更新定时任务：启用/停用、修改间隔、问题、简报窗口或保存开关。"""
    from backend import automations
    uid = _uid(request)
    row = automations.get_automation(aid)
    if row is None or row.get("user_id") != uid:
        raise HTTPException(status_code=404, detail="自动化不存在")
    data = payload.model_dump(exclude_unset=True)
    if "interval_minutes" in data:
        minutes = data["interval_minutes"]
        if minutes is None or minutes < 1 or minutes > 43200:
            raise HTTPException(status_code=400, detail="interval_minutes 必须在 1 到 43200 之间")
    if "hours" in data:
        hours = data["hours"]
        if hours is None or hours < 1 or hours > 720:
            raise HTTPException(status_code=400, detail="hours 必须在 1 到 720 之间")
    kind = row.get("kind") or "qa"
    if "query" in data:
        query = (data["query"] or "").strip()
        if kind in ("qa", "agent") and not query:
            raise HTTPException(status_code=400, detail="query 不能为空")
        if kind == "briefing" and not query:
            hours = data.get("hours") or row.get("hours") or 24
            query = f"AI 行业简报（近 {hours} 小时）"
        data["query"] = query
    data = {k: v for k, v in data.items() if v is not None}
    updated = automations.update_automation(aid, user_id=uid, **data)
    if updated is None:
        raise HTTPException(status_code=404, detail="自动化不存在")
    return updated


@app.get("/automations/runs")
def api_list_automation_runs(request: Request, limit: int = 20):
    """当前用户所有自动化任务的执行历史（新的在前）。"""
    from backend import automations
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 100 之间")
    return {"runs": automations.list_runs(user_id=_uid(request), limit=limit)}


@app.get("/automations/runs/stats")
def api_automation_run_stats(request: Request):
    """当前用户自动化执行统计：总数/成功/失败/失败率/最近失败摘要。"""
    from backend import automations
    return automations.run_stats(user_id=_uid(request))


@app.get("/automations/{aid}/runs")
def api_list_one_automation_runs(aid: int, request: Request, limit: int = 10):
    """某个自动化任务的执行历史（按用户隔离）。"""
    from backend import automations
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit 必须在 1 到 100 之间")
    row = automations.get_automation(aid)
    if row is None or row.get("user_id") != _uid(request):
        raise HTTPException(status_code=404, detail="自动化不存在")
    return {"automation_id": aid,
            "runs": automations.list_runs(automation_id=aid, limit=limit)}


@app.delete("/automations/{aid}")
def api_delete_automation(aid: int, request: Request):
    from backend import automations
    if not automations.delete_automation(aid, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="自动化不存在")
    return {"ok": True, "deleted": aid}


@app.post("/automations/{aid}/run")
def api_run_automation(aid: int, request: Request):
    from backend import automations
    row = automations.get_automation(aid)
    if row is None or row.get("user_id") != _uid(request):
        raise HTTPException(status_code=404, detail="自动化不存在")
    return automations.run_automation(aid)


# ==================== 反馈（赞/踩） ====================

class FeedbackIn(BaseModel):
    question: str = ""
    answer: str = ""
    rating: int
    comment: str = ""


@app.post("/feedback")
def create_feedback(payload: FeedbackIn, request: Request):
    if payload.rating not in (1, -1):
        raise HTTPException(status_code=400, detail="rating 只能是 1（赞）或 -1（踩）")
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO feedback (user_id, question, answer, rating, comment) "
            "VALUES (?, ?, ?, ?, ?)",
            (_uid(request), payload.question, payload.answer, payload.rating, payload.comment),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@app.get("/feedback/stats")
def feedback_stats(request: Request):
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT rating, COUNT(*) c FROM feedback WHERE user_id = ? GROUP BY rating",
            (_uid(request),),
        ).fetchall()
    finally:
        conn.close()
    counts = {int(r["rating"]): r["c"] for r in rows}
    likes, dislikes = counts.get(1, 0), counts.get(-1, 0)
    return {"likes": likes, "dislikes": dislikes, "total": likes + dislikes}


@app.get("/feedback")
def feedback_list(request: Request):
    """当前用户的反馈记录（前端渲染历史消息时，把已点过的 👍/👎 标出来）。"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT question, answer, rating FROM feedback "
            "WHERE user_id = ? ORDER BY id DESC LIMIT 200",
            (_uid(request),),
        ).fetchall()
    finally:
        conn.close()
    return {"feedback": [dict(r) for r in rows]}


# ==================== 站内通知 ====================

@app.get("/notifications/unread-count")
def api_unread_notification_count(request: Request):
    """当前用户未读通知数（轻量接口，供侧边栏徽标轮询）。"""
    from backend import notifications
    return {"unread": notifications.unread_count(user_id=_uid(request))}


@app.get("/notifications")
def api_list_notifications(request: Request, unread_only: bool = False):
    """当前用户的通知列表（最多 100 条）；unread_only=true 只看未读。"""
    from backend import notifications
    uid = _uid(request)
    items = notifications.list_notifications(user_id=uid, unread_only=unread_only)
    return {"notifications": items, "unread": notifications.unread_count(user_id=uid)}


@app.post("/notifications/{nid}/read")
def api_read_notification(nid: int, request: Request):
    from backend import notifications
    if not notifications.mark_read(nid, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="通知不存在")
    return {"ok": True}


@app.post("/notifications/read-all")
def api_read_all_notifications(request: Request):
    from backend import notifications
    notifications.mark_all_read(user_id=_uid(request))
    return {"ok": True}


@app.delete("/notifications/read")
def api_clear_read_notifications(request: Request):
    """清空已读通知（未读保留）。"""
    from backend import notifications
    deleted = notifications.clear_read(user_id=_uid(request))
    return {"ok": True, "deleted": deleted}


@app.delete("/notifications/{nid}")
def api_delete_notification(nid: int, request: Request):
    from backend import notifications
    if not notifications.delete_notification(nid, user_id=_uid(request)):
        raise HTTPException(status_code=404, detail="通知不存在")
    return {"ok": True, "deleted": nid}


# ==================== 用户管理（管理员） ====================

def _is_admin(request: Request) -> bool:
    """没开鉴权（本地单机）→ 视作管理员；开了 → 看 users.is_admin。"""
    from backend import auth as _auth
    if not _auth.auth_enabled():
        return True
    user = getattr(request.state, "user", None) or {}
    uid = user.get("sub")
    if not uid:
        return False
    conn = get_connection()
    try:
        row = conn.execute("SELECT is_admin FROM users WHERE id = ?", (uid,)).fetchone()
        return bool(row and row["is_admin"])
    finally:
        conn.close()


@app.get("/auth/users")
def auth_users(request: Request):
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, username, created_at, is_admin, disabled FROM users ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return {"users": [dict(r) for r in rows]}


class AdminCreateUserIn(BaseModel):
    username: str
    password: str
    is_admin: bool = False


@app.post("/auth/users")
def auth_create_user(payload: AdminCreateUserIn, request: Request):
    """管理员直接建用户（页面上「新建用户」用）。"""
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    username = (payload.username or "").strip()
    password = payload.password or ""
    if not (3 <= len(username) <= 32):
        raise HTTPException(status_code=400, detail="用户名需 3-32 个字符")
    from backend import auth as _auth
    pw_ok, pw_reason = _auth.validate_password_strength(password)
    if not pw_ok:
        raise HTTPException(status_code=400, detail=pw_reason)
    if _auth.get_user_by_username(username):
        raise HTTPException(status_code=409, detail="用户名已存在")
    uid = _auth.create_user(username, password)
    if uid is None:
        raise HTTPException(status_code=409, detail="用户名已存在")
    conn = get_connection()
    try:
        if payload.is_admin:
            conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (uid,))
            conn.commit()
    finally:
        conn.close()
    return {"id": uid, "username": username, "is_admin": payload.is_admin}


@app.patch("/auth/users/{user_id}")
def auth_update_user(user_id: int, payload: dict, request: Request):
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    fields = {}
    if "is_admin" in payload:
        fields["is_admin"] = 1 if payload["is_admin"] else 0
    if "disabled" in payload:
        fields["disabled"] = 1 if payload["disabled"] else 0
    if not fields:
        raise HTTPException(status_code=400, detail="没有可更新的字段（is_admin / disabled）")
    conn = get_connection()
    try:
        sets = ", ".join(f"{k} = ?" for k in fields)
        if fields.get("disabled"):
            # 禁用用户 → 递增 token_version，让已签发的 token 立刻失效
            sets += ", token_version = COALESCE(token_version, 0) + 1"
        cur = conn.execute(f"UPDATE users SET {sets} WHERE id = ?",
                           (*fields.values(), user_id))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="用户不存在")
    finally:
        conn.close()
    return {"ok": True}


class AdminResetPasswordIn(BaseModel):
    new_password: str = ""


@app.post("/auth/users/{user_id}/reset-password")
def auth_admin_reset_password(user_id: int, payload: AdminResetPasswordIn,
                              request: Request):
    """管理员重置用户密码：更新哈希并递增 token_version（旧 token 全部失效）。"""
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    from backend import auth as _auth
    row = _auth.get_user(user_id)
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    new_password = payload.new_password or ""
    pw_ok, pw_reason = _auth.validate_password_strength(new_password)
    if not pw_ok:
        raise HTTPException(status_code=400, detail=pw_reason)
    _auth.update_password(user_id, new_password)
    _auth.bump_token_version(user_id)
    return {"ok": True, "user_id": user_id, "username": row["username"],
            "tokens_revoked": True}


@app.post("/auth/users/{user_id}/force-logout")
def auth_admin_force_logout(user_id: int, request: Request):
    """管理员强制某用户下线：递增 token_version，已签发 token 立即失效。"""
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    from backend import auth as _auth
    row = _auth.get_user(user_id)
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    _auth.bump_token_version(user_id)
    return {"ok": True, "user_id": user_id, "username": row["username"],
            "tokens_revoked": True}


@app.delete("/auth/users/{user_id}")
def auth_delete_user(user_id: int, request: Request):
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="用户不存在")
    finally:
        conn.close()
    return {"ok": True, "deleted": user_id}


# ---------------------------------------------------------------- 文档更新监视（document watch）

class WatchIntervalIn(BaseModel):
    interval_minutes: int = 30


class GitHubWatchIn(BaseModel):
    repo: str
    interval_minutes: int = 30
    space_id: int = 0


class UrlWatchIn(BaseModel):
    url: str
    interval_minutes: int = 30
    space_id: int = 0
    title: str = ""


@app.get("/watches")
def list_document_watches(request: Request, source_type: str = ""):
    from backend import document_watch
    return {"watches": document_watch.list_watches(_uid(request), source_type or None)}


@app.post("/watches/github")
def create_github_watch(payload: GitHubWatchIn, request: Request):
    from backend import document_watch
    try:
        watch = document_watch.start_github_watch(
            payload.repo, _uid(request), payload.interval_minutes, payload.space_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        document_watch.kick()
    except Exception:
        pass
    return {"watch": watch}


@app.post("/watches/url")
def create_url_watch(payload: UrlWatchIn, request: Request):
    """网页数据源接入知识库：首次到期抓取自动建文档，后续变更新增版本。"""
    from backend import document_watch
    try:
        watch = document_watch.start_url_watch(
            payload.url, _uid(request), payload.interval_minutes, payload.space_id, payload.title
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        document_watch.kick()
    except Exception:
        pass
    return {"watch": watch}


@app.get("/documents/{document_id}/watch")
def get_document_watch(document_id: int, request: Request):
    from backend import document_watch
    return {"watch": document_watch.get_watch_for_document(document_id, _uid(request))}


@app.post("/documents/{document_id}/watch")
def start_document_watch(document_id: int, request: Request,
                         payload: WatchIntervalIn | None = None):
    from backend import document_watch
    interval = payload.interval_minutes if payload else 30
    try:
        watch = document_watch.start_document_watch(document_id, _uid(request), interval)
    except LookupError:
        raise HTTPException(status_code=404, detail="文档不存在")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"watch": watch}


@app.post("/watches/{watch_id}/run")
def run_document_watch(watch_id: int, request: Request):
    from backend import document_watch
    if document_watch.get_watch(watch_id, _uid(request)) is None:
        raise HTTPException(status_code=404, detail="监视记录不存在")
    return {"result": document_watch.sync_watch(watch_id)}


@app.get("/watches/{watch_id}/runs")
def document_watch_runs(watch_id: int, request: Request, limit: int = 20):
    from backend import document_watch
    rows = document_watch.list_sync_runs(watch_id, _uid(request), limit)
    if rows is None:
        raise HTTPException(status_code=404, detail="监视记录不存在")
    return {"runs": rows}


@app.delete("/watches/{watch_id}")
def stop_document_watch(watch_id: int, request: Request):
    from backend import document_watch
    if not document_watch.stop_watch(watch_id, _uid(request)):
        raise HTTPException(status_code=404, detail="监视记录不存在")
    return {"ok": True}
