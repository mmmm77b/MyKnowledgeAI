# 导入sqlite3，Python自带轻量关系型数据库
import os
import sqlite3
# Path用于跨平台路径管理，自动适配Windows、Linux、macOS路径写法
from pathlib import Path
# 获取当前文件的上一级目录，也就是项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent


def data_dir():
    """数据目录：默认项目下 data/；设了 MKAI_DATA_DIR 就用它（Electron 桌面端把数据指到项目 data/）。"""
    env = os.environ.get("MKAI_DATA_DIR", "").strip()
    return Path(env) if env else (BASE_DIR / "data")


# 定义存放数据的文件夹路径
DATA_DIR = data_dir()
# 文件夹不存在则新建，已存在不会报错
DATA_DIR.mkdir(exist_ok=True)
# sqlite数据库文件完整路径
DB_PATH = DATA_DIR / "knowledge.db"

# bge-m3 的向量维度（chunk_vec 虚表按这个建）
VECTOR_DIMENSION = 1024

# sqlite-vec 扩展是否可用（不可用时检索退回全表扫描）
_vec_available = None


def _load_vec(conn):
    """给连接加载 sqlite-vec 扩展（vec0 虚表 / 向量函数要用）。

    返回 True/False。没装 sqlite-vec 时静默返回 False —— 主流程不受影响。
    """
    global _vec_available
    try:
        import sqlite_vec
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        _vec_available = True
        return True
    except Exception:
        try:
            conn.enable_load_extension(False)
        except Exception:
            pass
        _vec_available = False
        return False


def vec_available():
    """sqlite-vec 是否可用。还没探测过就现在探一次。

    Postgres 模式（MKAI_DB_URL）→ False：没有 chunk_vec 虚表，检索走全表余弦。
    """
    global _vec_available
    from backend import pg_compat
    if pg_compat.using_postgres():
        return False
    if _vec_available is None:
        conn = sqlite3.connect(DB_PATH)
        try:
            _load_vec(conn)
        finally:
            conn.close()
    return bool(_vec_available)


def pgvector_available():
    """Postgres 模式是否有 pgvector（chunks.embedding_vec 列 + 扩展）。

    非 PG 模式 → False（走 SQLite 的 sqlite-vec 路径）。
    每次调用都探测（便宜：查 pg_extension 表）；失败返回 False。
    """
    from backend import pg_compat
    if not pg_compat.using_postgres():
        return False
    try:
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT 1 AS ok FROM pg_extension WHERE extname = 'vector'"
            ).fetchone()
            if not row:
                return False
            col = conn.execute(
                "SELECT 1 AS ok FROM information_schema.columns "
                "WHERE table_name = 'chunks' AND column_name = 'embedding_vec'"
            ).fetchone()
            return bool(col)
        finally:
            conn.close()
    except Exception:
        return False


def get_connection():
    """获取数据库连接。

    默认 SQLite（sqlite3.Row → 可按字段名读）。
    设了 MKAI_DB_URL → 走 backend.pg_compat（Postgres，接口一样）。

    SQLite 并发设置：WAL（读写不互相阻塞）+ busy_timeout（等锁 5 秒）
    + foreign_keys=ON（删除级联生效，不再靠手写删子表）。
    """
    from backend import pg_compat
    if pg_compat.using_postgres():
        return pg_compat.connect()

    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    _load_vec(conn)
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
    except Exception:
        pass   # 只读/临时库等场景下 PRAGMA 失败不影响主流程
    return conn
def _migration_001_baseline(conn):
    """基线 schema：全部表的创建（幂等）。

    版本化由 init_db() 按 schema_migrations 表驱动，见 MIGRATIONS。
    """

    # 创建文档表
    conn.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 创建知识片段表
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            embedding TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (document_id)
                REFERENCES documents(id)
                ON DELETE CASCADE
        )
    """)
    # 检查 chunks 表是否已经存在 embedding 字段
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(chunks)")
    columns = [row["name"] for row in cursor.fetchall()]

    # 如果不存在，就自动添加
    if "embedding" not in columns:
        cursor.execute("ALTER TABLE chunks ADD COLUMN embedding TEXT")
        print("已为 chunks 表添加 embedding 字段")

    # 热点采集用到的字段：文档来源、标题、结构化笔记
    _ensure_column(conn, "documents", "source_url", "TEXT")
    _ensure_column(conn, "documents", "title", "TEXT")
    _ensure_column(conn, "documents", "summary", "TEXT")

    # 采集源状态表：记录每个源最后用的后端、健康情况
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            weight REAL DEFAULT 1.0,
            backend TEXT,
            ok INTEGER,
            latency_ms INTEGER,
            last_run_at TEXT,
            last_error TEXT
        )
    """)

    # 抓到的条目。同一篇文章可能出现在多个源，
    # 所以 url_hash 不唯一，靠聚类做"多源佐证"。
    conn.execute("""
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL,
            external_id TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            url_hash TEXT NOT NULL,
            title_simhash TEXT,
            summary TEXT,
            published_at TEXT NOT NULL,
            engagement REAL DEFAULT 0,
            document_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (source_id, external_id)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_url_hash ON items(url_hash)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at)"
    )

    # 收录任务状态表：把原来放在进程内字典的状态落库。
    # 好处：多 worker 共享、进程重启不丢（配合启动时的崩溃恢复）。
    # note 存 JSON 文本；running/needs_text 用 0/1（SQLite 无布尔）。
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ingest_tasks (
            item_id INTEGER PRIMARY KEY,
            running INTEGER DEFAULT 0,
            document_id INTEGER,
            chunks INTEGER DEFAULT 0,
            note TEXT,
            error TEXT,
            needs_text INTEGER DEFAULT 0,
            reason TEXT,
            extract_backend TEXT,
            started_at TEXT,
            finished_at TEXT
        )
    """)

    # 会话记忆表（多轮对话）：一个 session 对应多轮消息。
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id)"
    )

    # 向量索引虚表（sqlite-vec）：chunk_id 对应 chunks.id，cosine 距离
    # 没装 sqlite-vec 就跳过（检索会退回全表扫描）
    if _vec_available:
        try:
            conn.execute(f"""
                CREATE VIRTUAL TABLE IF NOT EXISTS chunk_vec USING vec0(
                    chunk_id integer primary key,
                    embedding float[{VECTOR_DIMENSION}] distance_metric=cosine
                )
            """)
        except Exception as exc:
            print("创建 chunk_vec 失败：", exc)

    # 抓取锁（跨进程互斥）：多 worker 时只让一个进程抓。
    # owner 是抢到锁的进程标识，expires_at 过期后可被重新抢（防死锁）。
    conn.execute("""
        CREATE TABLE IF NOT EXISTS crawl_lock (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            owner TEXT,
            expires_at TEXT
        )
    """)
    conn.execute("INSERT OR IGNORE INTO crawl_lock (id) VALUES (1)")


def _ensure_column(conn, table, column, ddl):
    """SQLite 没有 ADD COLUMN IF NOT EXISTS，自己查一下再补。"""
    columns = [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        print(f"已为 {table} 表添加 {column} 字段")


# ---------------------------------------------------------------- schema 版本化
# 以后改 schema（加表/加列）就在 MIGRATIONS 末尾加一条更大的 version，
# init_db() 会只跑「没跑过」的迁移，并把版本记进 schema_migrations 表。

def _migration_002_users(conn):
    """用户表（认证 / 多用户）。

    password_hash 存 pbkdf2 哈希（salt$hash），见 backend/auth.py。
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)


def _migration_003_user_isolation(conn):
    """多用户数据隔离：documents / sessions 加 user_id。

    0 = 本地默认用户（没开 MKAI_AUTH 时全部数据都归 0）。
    chunks 通过 document_id 关联、messages 通过 session_id 关联，不用加列。
    """
    _ensure_column(conn, "documents", "user_id", "INTEGER DEFAULT 0")
    _ensure_column(conn, "sessions", "user_id", "INTEGER DEFAULT 0")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_user ON documents(user_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")


def _migration_004_automations_feedback_admin(conn):
    """自动化（定时研究）+ 反馈（赞/踩）+ 用户管理（is_admin/disabled）。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS automations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            query TEXT NOT NULL,
            interval_minutes INTEGER NOT NULL DEFAULT 1440,
            enabled INTEGER NOT NULL DEFAULT 1,
            last_run_at TEXT,
            last_result TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            question TEXT,
            answer TEXT,
            rating INTEGER NOT NULL,
            comment TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    _ensure_column(conn, "users", "is_admin", "INTEGER DEFAULT 0")
    _ensure_column(conn, "users", "disabled", "INTEGER DEFAULT 0")


def _migration_005_notifications(conn):
    """自动化通知：automations 跑完 → 一条未读通知。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            text TEXT NOT NULL,
            read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)


def _migration_006_message_sources(conn):
    """assistant 消息带「参考知识片段」（历史渲染时恢复引用来源）。"""
    _ensure_column(conn, "messages", "sources", "TEXT")


def _migration_007_content_agent(conn):
    """内容理解与推荐 Agent：主线 / 分区状态 / MD5 去重 / 推荐摘要。"""
    _ensure_column(conn, "users", "mainline", "TEXT")
    _ensure_column(conn, "documents", "status", "TEXT DEFAULT 'active'")
    _ensure_column(conn, "documents", "md5", "TEXT")
    _ensure_column(conn, "documents", "recommend", "TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status)")


def _migration_008_token_version(conn):
    """token 吊销：users.token_version，签发时写进 payload；改密码/禁用/登出时 +1。"""
    _ensure_column(conn, "users", "token_version", "INTEGER DEFAULT 0")


def _migration_009_fts5(conn):
    """关键词检索升级：chunks_fts（FTS5 虚表，中文 bigram 分词）。

    列：chunk_id（不索引）、tokens（bigram 串）。
    查询时 JOIN chunks 取回正文，并用 bm25() 打分。
    """
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
        USING fts5(chunk_id UNINDEXED, tokens, tokenize='unicode61')
        """
    )
    from backend import fts_index
    fts_index.rebuild(conn)


def _migration_010_enrich(conn):
    """内容理解 Agent 异步分析：documents.enrich（状态）+ enrich_error。

    pending / running / done / error；老文档 NULL → 前端视为 done。
    """
    _ensure_column(conn, "documents", "enrich", "TEXT")
    _ensure_column(conn, "documents", "enrich_error", "TEXT")


def _migration_011_indexes(conn):
    """查询索引 + 清理 FTS 孤儿行（历史上删文档时顺序写反留下的）。"""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_chunks_doc_idx ON chunks(document_id, chunk_index)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_documents_user_status ON documents(user_id, status)"
    )
    # FTS 孤儿清理：chunks_fts 里 chunk_id 已不在 chunks 中的行
    from backend import fts_index
    if fts_index.fts_available(conn):
        fts_index.rebuild(conn)


def _migration_012_agent_runs(conn):
    """Agent 运行记录：保存每次运行的问题/答案/步骤/状态/耗时，可回看与评估。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            question TEXT NOT NULL,
            answer TEXT,
            steps TEXT,
            status TEXT DEFAULT 'ok',
            error TEXT,
            max_steps INTEGER DEFAULT 5,
            elapsed_ms INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_runs_user ON agent_runs(user_id, id)")


def _migration_013_learning_attempts(conn):
    """学习答题记录：保存每次自测作答，用于学习历史和掌握度统计。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS learning_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            topic TEXT NOT NULL,
            level TEXT DEFAULT 'beginner',
            question TEXT NOT NULL,
            selected_index INTEGER,
            answer_index INTEGER,
            correct INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_learning_attempts_user ON learning_attempts(user_id, id)"
    )


def _migration_014_learning_plans(conn):
    """学习计划：按主题生成的循序渐进步骤（每步目标/任务/检验点），可回看。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS learning_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            topic TEXT NOT NULL,
            level TEXT DEFAULT 'beginner',
            title TEXT,
            goal TEXT,
            steps TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_learning_plans_user ON learning_plans(user_id, id)"
    )


def _migration_015_learning_plan_progress(conn):
    """学习计划进度：completed_steps 存已完成步骤下标的 JSON 数组。"""
    _ensure_column(conn, "learning_plans", "completed_steps", "TEXT")


def _migration_016_memories(conn):
    """长期记忆：用户偏好/背景/学习目标（Agent 与学习讲解注入用）。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memories_user ON memories(user_id, id)"
    )


def _migration_017_agent_role(conn):
    """Agent 专业角色：agent_runs.agent_role 记录本次运行使用的角色。"""
    _ensure_column(conn, "agent_runs", "agent_role", "TEXT DEFAULT 'general'")


def _migration_018_mcp_call_logs(conn):
    """MCP Server 调用日志：外部 AI 客户端调用工具/资源/提示词的审计记录。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mcp_call_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            args TEXT,
            ok INTEGER DEFAULT 1,
            elapsed_ms INTEGER,
            error TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mcp_call_logs_kind ON mcp_call_logs(kind, id)"
    )


def _migration_019_agent_approvals(conn):
    """Agent 工具权限确认：挂起待确认的工具调用与恢复检查点。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            tool TEXT NOT NULL,
            args TEXT,
            state TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            decided_at TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_approvals_user ON agent_approvals(user_id, id)"
    )


def _migration_020_automation_briefing(conn):
    """定时任务支持行业简报：automations 增加 kind / hours / save_to_kb。"""
    _ensure_column(conn, "automations", "kind", "TEXT DEFAULT 'qa'")
    _ensure_column(conn, "automations", "hours", "INTEGER DEFAULT 24")
    _ensure_column(conn, "automations", "save_to_kb", "INTEGER DEFAULT 0")


def _migration_021_automation_runs(conn):
    """自动化执行历史：每次 run_automation 的成功/失败记录。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS automation_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            automation_id INTEGER NOT NULL,
            user_id INTEGER DEFAULT 0,
            kind TEXT DEFAULT 'qa',
            status TEXT DEFAULT 'ok',
            result TEXT,
            error TEXT,
            elapsed_ms INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_automation_runs_automation "
        "ON automation_runs(automation_id, id)"
    )


def _migration_022_agent_approval_preview(conn):
    """Agent 审批记录补操作预览：agent_approvals.preview（确认卡片的人类可读摘要）。"""
    _ensure_column(conn, "agent_approvals", "preview", "TEXT")


def _migration_023_agent_approval_session(conn):
    """Agent 审批记录关联会话：agent_approvals.session_id（批准后答案写回该会话）。"""
    _ensure_column(conn, "agent_approvals", "session_id", "INTEGER DEFAULT 0")


def _migration_024_spaces(conn):
    """知识空间（多知识库）：spaces 表 + documents.space_id（0 = 未分组）。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS spaces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 0,
            name TEXT NOT NULL,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, name)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_spaces_user ON spaces(user_id, id)"
    )
    _ensure_column(conn, "documents", "space_id", "INTEGER DEFAULT 0")


def _migration_025_embedding_meta(conn):
    """embedding 模型版本化 + 缺向量状态：
    chunks.vector_status / vector_error + embedding_meta 单行元数据表。
    """
    from backend.embedding import MODEL_NAME

    _ensure_column(conn, "chunks", "vector_status", "TEXT DEFAULT 'ok'")
    _ensure_column(conn, "chunks", "vector_error", "TEXT")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            model TEXT,
            dim INTEGER,
            updated_at TEXT
        )
    """)
    conn.execute(
        "INSERT OR IGNORE INTO embedding_meta (id, model, dim, updated_at) "
        "VALUES (1, ?, ?, CURRENT_TIMESTAMP)",
        (MODEL_NAME, VECTOR_DIMENSION),
    )
    # 老数据里 embedding 为空的 chunk 标成 missing（其余默认 ok）
    conn.execute(
        "UPDATE chunks SET vector_status = 'missing' "
        "WHERE embedding IS NULL OR embedding = ''"
    )


def _migration_026_chunk_vec_user(conn):
    """chunk_vec 加 user_id 元数据列：多用户 KNN 在 SQL 里过滤，不再事后过滤漏检。

    sqlite-vec 的 vec0 虚表不支持 ALTER ADD COLUMN → 重建并回填（chunks.embedding 是 JSON）。
    """
    if not _vec_available:
        return
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(chunk_vec)")]
    except Exception:
        cols = []
    if "user_id" in cols:
        return
    conn.execute("DROP TABLE IF EXISTS chunk_vec")
    conn.execute(f"""
        CREATE VIRTUAL TABLE chunk_vec USING vec0(
            chunk_id integer primary key,
            embedding float[{VECTOR_DIMENSION}] distance_metric=cosine,
            user_id integer
        )
    """)
    import json as _json
    import sqlite_vec

    rows = conn.execute(
        "SELECT c.id AS id, c.embedding AS embedding, COALESCE(d.user_id, 0) AS user_id "
        "FROM chunks c LEFT JOIN documents d ON d.id = c.document_id "
        "WHERE c.embedding IS NOT NULL AND c.embedding != ''"
    ).fetchall()
    for r in rows:
        try:
            vec = _json.loads(r["embedding"])
            conn.execute(
                "INSERT INTO chunk_vec (chunk_id, embedding, user_id) VALUES (?, ?, ?)",
                (r["id"], sqlite_vec.serialize_float32(vec), int(r["user_id"] or 0)),
            )
        except Exception:
            continue


def _migration_027_crawl_status(conn):
    """抓取状态落库：crawl_status 单行表（id=1），多 worker / 多进程共享同一份状态。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS crawl_status (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            running INTEGER DEFAULT 0,
            started_at TEXT,
            finished_at TEXT,
            added INTEGER DEFAULT 0,
            sources TEXT,
            error TEXT
        )
    """)
    conn.execute("INSERT OR IGNORE INTO crawl_status (id) VALUES (1)")


def _migration_028_space_order_archive(conn):
    """知识空间排序与归档：spaces 增加 sort_order / archived（默认 0）。"""
    _ensure_column(conn, "spaces", "sort_order", "INTEGER DEFAULT 0")
    _ensure_column(conn, "spaces", "archived", "INTEGER DEFAULT 0")


def _migration_029_document_parse_meta(conn):
    """解析元数据：documents 增加 parse_meta（JSON：页数/OCR/表格/warnings）。"""
    _ensure_column(conn, "documents", "parse_meta", "TEXT")


def _migration_030_document_watch(conn):
    """文档更新监视：document_watch（watch 配置/状态）+ document_sync_run（同步历史）。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS document_watch (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL DEFAULT 0,
            source_type TEXT NOT NULL DEFAULT 'url',
            source_ref TEXT NOT NULL,
            document_id INTEGER,
            title TEXT,
            content_hash TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            interval_minutes INTEGER NOT NULL DEFAULT 30,
            next_sync_at TEXT,
            last_synced_at TEXT,
            fail_count INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT
        )
    """)
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_document_watch_src "
        "ON document_watch(user_id, source_type, source_ref)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_document_watch_due "
        "ON document_watch(enabled, next_sync_at)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS document_sync_run (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            watch_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            document_id INTEGER,
            message TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_document_sync_run_watch "
        "ON document_sync_run(watch_id, id)"
    )


def _migration_031_crawl_runs(conn):
    """抓取轮次账本：每轮 fetched / new_items / ingested / ok/failed / duration。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS crawl_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT,
            finished_at TEXT,
            fetched INTEGER NOT NULL DEFAULT 0,
            new_items INTEGER NOT NULL DEFAULT 0,
            ingested INTEGER NOT NULL DEFAULT 0,
            ok_sources INTEGER NOT NULL DEFAULT 0,
            failed_sources INTEGER NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            error TEXT DEFAULT ''
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_crawl_runs_started ON crawl_runs(started_at)")
    try:
        import json
        from datetime import datetime
        row = conn.execute(
            "SELECT started_at, finished_at, added, sources, error FROM crawl_status WHERE id = 1"
        ).fetchone()
        if row and row["finished_at"] and not conn.execute("SELECT COUNT(*) FROM crawl_runs").fetchone()[0]:
            sources = json.loads(row["sources"] or "[]")
            fetched = sum(int(s.get("count") or 0) for s in sources)
            ok = sum(1 for s in sources if s.get("ok"))
            try:
                ms = int((datetime.fromisoformat(row["finished_at"]) - datetime.fromisoformat(row["started_at"])).total_seconds() * 1000)
            except Exception:
                ms = 0
            ingested = 0
            try:
                ingested = conn.execute(
                    "SELECT COUNT(*) FROM items WHERE document_id IS NOT NULL AND "
                    "datetime(created_at) BETWEEN datetime(?) AND datetime(?)",
                    (row["started_at"], row["finished_at"]),
                ).fetchone()[0]
            except Exception:
                pass
            conn.execute(
                "INSERT INTO crawl_runs (started_at, finished_at, fetched, new_items, ingested, "
                "ok_sources, failed_sources, duration_ms, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (row["started_at"], row["finished_at"], fetched, int(row["added"] or 0), ingested,
                 ok, max(0, len(sources) - ok), ms, (row["error"] or "")[:500]),
            )
    except Exception:
        pass


def _migration_032_watch_space(conn):
    """数据源归属知识空间：document_watch.space_id（0=未分组）。"""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(document_watch)").fetchall()]
    if "space_id" not in cols:
        conn.execute("ALTER TABLE document_watch ADD COLUMN space_id INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_document_watch_space "
        "ON document_watch(user_id, space_id)"
    )


MIGRATIONS = [
    (1, "baseline: documents/chunks/sources/items/ingest_tasks/sessions/messages/chunk_vec/crawl_lock",
     _migration_001_baseline),
    (2, "users: 用户表（认证/多用户）", _migration_002_users),
    (3, "user_isolation: documents.user_id / sessions.user_id", _migration_003_user_isolation),
    (4, "automations + feedback + users.is_admin/disabled", _migration_004_automations_feedback_admin),
    (5, "notifications: 自动化通知", _migration_005_notifications),
    (6, "messages.sources: 历史消息带参考片段", _migration_006_message_sources),
    (7, "content_agent: users.mainline + documents.status/md5/recommend", _migration_007_content_agent),
    (8, "token_version: users.token_version（token 吊销）", _migration_008_token_version),
    (9, "fts5: chunks_fts 关键词索引（中文 bigram）", _migration_009_fts5),
    (10, "enrich: documents.enrich/enrich_error（异步分析状态）", _migration_010_enrich),
    (11, "indexes: chunks(document_id)/feedback(user_id)/documents(user_id,status)", _migration_011_indexes),
    (12, "agent_runs: Agent 运行记录（问题/答案/步骤/状态/耗时）", _migration_012_agent_runs),
    (13, "learning_attempts: 学习答题记录（主题/难度/题目/是否正确）", _migration_013_learning_attempts),
    (14, "learning_plans: 学习计划（主题/难度/标题/目标/步骤）", _migration_014_learning_plans),
    (15, "learning_plan_progress: learning_plans.completed_steps（完成步骤）", _migration_015_learning_plan_progress),
    (16, "memories: 用户长期记忆（偏好/背景/学习目标）", _migration_016_memories),
    (17, "agent_role: agent_runs.agent_role（专业 Agent 角色）", _migration_017_agent_role),
    (18, "mcp_call_logs: MCP Server 调用日志", _migration_018_mcp_call_logs),
    (19, "agent_approvals: Agent 工具权限确认", _migration_019_agent_approvals),
    (20, "automation_briefing: automations.kind/hours/save_to_kb", _migration_020_automation_briefing),
    (21, "automation_runs: 自动化执行历史", _migration_021_automation_runs),
    (22, "agent_approval_preview: agent_approvals.preview（操作预览）",
     _migration_022_agent_approval_preview),
    (23, "agent_approval_session: agent_approvals.session_id（审批关联会话）",
     _migration_023_agent_approval_session),
    (24, "spaces: 知识空间（spaces 表 + documents.space_id）", _migration_024_spaces),
    (25, "embedding_meta: chunks.vector_status/vector_error + embedding_meta 模型版本",
     _migration_025_embedding_meta),
    (26, "chunk_vec_user: chunk_vec 加 user_id 元数据列（多用户 KNN 过滤）",
     _migration_026_chunk_vec_user),
    (27, "crawl_status: 抓取状态落库（多 worker 共享）", _migration_027_crawl_status),
    (28, "space_order_archive: spaces.sort_order/archived（排序与归档）",
     _migration_028_space_order_archive),
    (29, "document_parse_meta: documents.parse_meta（解析元数据与 warnings）",
     _migration_029_document_parse_meta),
    (30, "document_watch: 文档更新监视 document_watch + document_sync_run",
     _migration_030_document_watch),
    (31, "crawl_runs: 每轮抓取/入库统计", _migration_031_crawl_runs),
    (32, "watch_space: document_watch.space_id（数据源归属知识空间）",
     _migration_032_watch_space),
]


def _ensure_migrations_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT,
            applied_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)


def get_schema_version():
    """当前库的 schema 版本（已应用的最大 version）；没有表返回 0。"""
    conn = get_connection()
    try:
        try:
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        except Exception:
            return 0
        return int(row[0] or 0) if row else 0
    finally:
        conn.close()


def _pg_init():
    """Postgres 模式的初始化：DDL 建表 + 记 schema_migrations（幂等）。

    pgvector 的部分（CREATE EXTENSION / vector 列 / hnsw 索引）容错：
    没装扩展或没权限就跳过 → 检索自动退回全表余弦。
    """
    from backend.pg_schema import PG_SCHEMA_SQL, PG_MIGRATION_ROWS

    conn = get_connection()
    try:
        for stmt in PG_SCHEMA_SQL.split(";"):
            if not stmt.strip():
                continue
            try:
                conn.execute(stmt)
            except Exception as exc:
                # pgvector 相关（扩展/列/索引）失败不影响其它表
                msg = str(exc).lower()
                if "vector" in msg or "extension" in msg:
                    print(f"[pg_init] 跳过 pgvector 语句：{exc}")
                    conn.rollback()
                else:
                    raise
        # 老库补列（CREATE TABLE IF NOT EXISTS 不会给已有表加列）
        try:
            conn.execute(
                "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_vec vector(1024)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_vec ON chunks "
                "USING hnsw (embedding_vec vector_cosine_ops)"
            )
        except Exception as exc:
            print(f"[pg_init] pgvector 列/索引补齐失败：{exc}")
            conn.rollback()
        # v7 内容理解 Agent 的列（老库补列）
        try:
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS mainline TEXT")
            conn.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'")
            conn.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS md5 TEXT")
            conn.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS recommend TEXT")
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER DEFAULT 0")
        except Exception as exc:
            print(f"[pg_init] content_agent 列补齐失败：{exc}")
            conn.rollback()
        # v20 定时行业简报的列（老库补列）
        try:
            conn.execute("ALTER TABLE automations ADD COLUMN IF NOT EXISTS kind TEXT DEFAULT 'qa'")
            conn.execute("ALTER TABLE automations ADD COLUMN IF NOT EXISTS hours INTEGER DEFAULT 24")
            conn.execute("ALTER TABLE automations ADD COLUMN IF NOT EXISTS save_to_kb INTEGER DEFAULT 0")
        except Exception as exc:
            print(f"[pg_init] automation_briefing 列补齐失败：{exc}")
            conn.rollback()
        # v24 知识空间列（老库补列）
        try:
            conn.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS space_id INTEGER DEFAULT 0")
        except Exception as exc:
            print(f"[pg_init] spaces 列补齐失败：{exc}")
            conn.rollback()
        # v25 embedding 模型版本化列（老库补列）
        try:
            conn.execute("ALTER TABLE chunks ADD COLUMN IF NOT EXISTS vector_status TEXT DEFAULT 'ok'")
            conn.execute("ALTER TABLE chunks ADD COLUMN IF NOT EXISTS vector_error TEXT")
        except Exception as exc:
            print(f"[pg_init] embedding_meta 列补齐失败：{exc}")
            conn.rollback()
        # v28 知识空间排序/归档列（老库补列）
        try:
            conn.execute("ALTER TABLE spaces ADD COLUMN IF NOT EXISTS sort_order INTEGER DEFAULT 0")
            conn.execute("ALTER TABLE spaces ADD COLUMN IF NOT EXISTS archived INTEGER DEFAULT 0")
        except Exception as exc:
            print(f"[pg_init] spaces sort/archive 列补齐失败：{exc}")
            conn.rollback()
        # v29 解析元数据列（老库补列）
        try:
            conn.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS parse_meta TEXT")
        except Exception as exc:
            print(f"[pg_init] documents parse_meta 列补齐失败：{exc}")
            conn.rollback()
        for version, name in PG_MIGRATION_ROWS:
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?) "
                "ON CONFLICT (version) DO NOTHING",
                (version, name),
            )
        conn.execute("INSERT INTO crawl_lock (id) VALUES (1) ON CONFLICT DO NOTHING")
        conn.execute("INSERT INTO crawl_status (id) VALUES (1) ON CONFLICT DO NOTHING")
        conn.commit()
    finally:
        conn.close()


def init_db():
    """初始化数据库：按 schema_migrations 逐条跑没应用过的迁移（幂等）。

    MKAI_DB_URL 设了 → 走 Postgres 的 DDL（backend.pg_schema）；否则 SQLite。
    """
    from backend import pg_compat
    if pg_compat.using_postgres():
        _pg_init()
        return

    with get_connection() as conn:
        _ensure_migrations_table(conn)
        applied = {
            row[0] for row in conn.execute("SELECT version FROM schema_migrations")
        }
        pending = [m for m in MIGRATIONS if m[0] not in applied]
        # 迁移前自动备份（库里有数据才备；空库没必要）
        if pending and applied:
            try:
                from backend import db_backup
                if conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] > 0:
                    db_backup.backup_now("pre-migrate-v%d" % pending[0][0])
            except Exception as exc:
                print("[db] 迁移前备份失败（继续迁移）：", exc)
        for version, name, fn in pending:
            fn(conn)
            conn.execute(
                "INSERT OR REPLACE INTO schema_migrations (version, name) VALUES (?, ?)",
                (version, name),
            )
        conn.commit()


# 直接运行本文件时执行建表
if __name__ == "__main__":
    init_db()
    print("schema version:", get_schema_version())
