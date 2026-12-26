"""Postgres 版的建表 DDL（和 SQLite 的 baseline + v2 users + v3 user_id 等价）。

设了 MKAI_DB_URL 时 database.init_db() 会走这里。没有 chunk_vec 虚表
（sqlite-vec 是 SQLite 的）→ 检索自动走全表余弦（retryeval._scan_search）。
"""

PG_SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id SERIAL PRIMARY KEY,
    filename TEXT NOT NULL,
    content TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    source_url TEXT,
    title TEXT,
    summary TEXT,
    user_id INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    md5 TEXT,
    recommend TEXT,
    space_id INTEGER DEFAULT 0,
    parse_meta TEXT
);

CREATE TABLE IF NOT EXISTS spaces (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    name TEXT NOT NULL,
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sort_order INTEGER DEFAULT 0,
    archived INTEGER DEFAULT 0,
    UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS chunks (
    id SERIAL PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding TEXT,
    embedding_vec vector(1024),
    vector_status TEXT DEFAULT 'ok',
    vector_error TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_chunks_embedding_vec ON chunks
    USING hnsw (embedding_vec vector_cosine_ops);

CREATE TABLE IF NOT EXISTS embedding_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    model TEXT,
    dim INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS sources (
    id SERIAL PRIMARY KEY,
    source_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    weight REAL DEFAULT 1.0,
    backend TEXT,
    ok INTEGER,
    latency_ms INTEGER,
    last_run_at TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS items (
    id SERIAL PRIMARY KEY,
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
);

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
);

CREATE TABLE IF NOT EXISTS sessions (
    id SERIAL PRIMARY KEY,
    title TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    user_id INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    sources TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS crawl_lock (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    owner TEXT,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS crawl_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    running INTEGER DEFAULT 0,
    started_at TEXT,
    finished_at TEXT,
    added INTEGER DEFAULT 0,
    sources TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS scheduler_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 1,
    interval_minutes INTEGER NOT NULL DEFAULT 30,
    last_run_at TEXT,
    next_run_at TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_admin INTEGER DEFAULT 0,
    disabled INTEGER DEFAULT 0,
    mainline TEXT,
    token_version INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS automations (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    query TEXT NOT NULL,
    interval_minutes INTEGER NOT NULL DEFAULT 1440,
    enabled INTEGER NOT NULL DEFAULT 1,
    kind TEXT DEFAULT 'qa',
    hours INTEGER DEFAULT 24,
    save_to_kb INTEGER DEFAULT 0,
    last_run_at TEXT,
    last_result TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS automation_runs (
    id SERIAL PRIMARY KEY,
    automation_id INTEGER NOT NULL,
    user_id INTEGER DEFAULT 0,
    kind TEXT DEFAULT 'qa',
    status TEXT DEFAULT 'ok',
    result TEXT,
    error TEXT,
    elapsed_ms INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS feedback (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    question TEXT,
    answer TEXT,
    rating INTEGER NOT NULL,
    comment TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    text TEXT NOT NULL,
    read INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    question TEXT NOT NULL,
    answer TEXT,
    steps TEXT,
    status TEXT DEFAULT 'ok',
    agent_role TEXT DEFAULT 'general',
    error TEXT,
    max_steps INTEGER DEFAULT 5,
    elapsed_ms INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS learning_attempts (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    topic TEXT NOT NULL,
    level TEXT DEFAULT 'beginner',
    question TEXT NOT NULL,
    selected_index INTEGER,
    answer_index INTEGER,
    correct INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS learning_plans (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    topic TEXT NOT NULL,
    level TEXT DEFAULT 'beginner',
    title TEXT,
    goal TEXT,
    steps TEXT,
    completed_steps TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS memories (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mcp_call_logs (
    id SERIAL PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    args TEXT,
    ok INTEGER DEFAULT 1,
    elapsed_ms INTEGER,
    error TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_approvals (
    id SERIAL PRIMARY KEY,
    user_id INTEGER DEFAULT 0,
    tool TEXT NOT NULL,
    args TEXT,
    state TEXT NOT NULL,
    preview TEXT,
    session_id INTEGER DEFAULT 0,
    status TEXT DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    decided_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT,
    applied_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_items_url_hash ON items(url_hash);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_documents_user ON documents(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_agent_runs_user ON agent_runs(user_id, id);
CREATE INDEX IF NOT EXISTS idx_learning_attempts_user ON learning_attempts(user_id, id);
CREATE INDEX IF NOT EXISTS idx_learning_plans_user ON learning_plans(user_id, id);
CREATE INDEX IF NOT EXISTS idx_memories_user ON memories(user_id, id);
CREATE INDEX IF NOT EXISTS idx_mcp_call_logs_kind ON mcp_call_logs(kind, id);
CREATE INDEX IF NOT EXISTS idx_agent_approvals_user ON agent_approvals(user_id, id);
CREATE INDEX IF NOT EXISTS idx_spaces_user ON spaces(user_id, id);

CREATE TABLE IF NOT EXISTS document_watch (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL DEFAULT 0,
    source_type TEXT NOT NULL DEFAULT 'url',
    source_ref TEXT NOT NULL,
    document_id INTEGER,
    title TEXT,
    content_hash TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    interval_minutes INTEGER NOT NULL DEFAULT 30,
    space_id INTEGER NOT NULL DEFAULT 0,
    next_sync_at TEXT,
    last_synced_at TEXT,
    fail_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_document_watch_src
    ON document_watch(user_id, source_type, source_ref);
CREATE INDEX IF NOT EXISTS idx_document_watch_due
    ON document_watch(enabled, next_sync_at);
ALTER TABLE document_watch ADD COLUMN IF NOT EXISTS space_id INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS document_sync_run (
    id SERIAL PRIMARY KEY,
    watch_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    document_id INTEGER,
    message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_document_sync_run_watch
    ON document_sync_run(watch_id, id);

CREATE TABLE IF NOT EXISTS crawl_runs (
    id SERIAL PRIMARY KEY,
    started_at TEXT,
    finished_at TEXT,
    fetched INTEGER NOT NULL DEFAULT 0,
    new_items INTEGER NOT NULL DEFAULT 0,
    ingested INTEGER NOT NULL DEFAULT 0,
    ok_sources INTEGER NOT NULL DEFAULT 0,
    failed_sources INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_crawl_runs_started ON crawl_runs(started_at);
"""

# sqlite MIGRATIONS 的三条（版本、名字）——PG 建完表后写进 schema_migrations
PG_MIGRATION_ROWS = [
    (1, "baseline: documents/chunks/sources/items/ingest_tasks/sessions/messages/crawl_lock"),
    (2, "users: 用户表（认证/多用户）"),
    (3, "user_isolation: documents.user_id / sessions.user_id"),
    (4, "automations + feedback + users.is_admin/disabled"),
    (5, "notifications: 自动化通知"),
    (6, "messages.sources: 历史消息带参考片段"),
    (7, "content_agent: users.mainline + documents.status/md5/recommend"),
    (8, "token_version: users.token_version（token 吊销）"),
    (12, "agent_runs: Agent 运行记录（问题/答案/步骤/状态/耗时）"),
    (13, "learning_attempts: 学习答题记录（主题/难度/题目/是否正确）"),
    (14, "learning_plans: 学习计划（主题/难度/标题/目标/步骤）"),
    (15, "learning_plan_progress: learning_plans.completed_steps（完成步骤）"),
    (16, "memories: 用户长期记忆（偏好/背景/学习目标）"),
    (17, "agent_role: agent_runs.agent_role（专业 Agent 角色）"),
    (18, "mcp_call_logs: MCP Server 调用日志"),
    (19, "agent_approvals: Agent 工具权限确认"),
    (20, "automation_briefing: automations.kind/hours/save_to_kb"),
    (21, "automation_runs: 自动化执行历史"),
    (22, "agent_approval_preview: agent_approvals.preview（操作预览）"),
    (23, "agent_approval_session: agent_approvals.session_id（审批关联会话）"),
    (24, "spaces: 知识空间（spaces 表 + documents.space_id）"),
    (25, "embedding_meta: chunks.vector_status/vector_error + embedding_meta 模型版本"),
    (26, "chunk_vec_user: chunk_vec 加 user_id 元数据列（多用户 KNN 过滤）"),
    (27, "crawl_status: 抓取状态落库（多 worker 共享）"),
    (28, "space_order_archive: spaces.sort_order/archived（排序与归档）"),
    (29, "document_parse_meta: documents.parse_meta（解析元数据与 warnings）"),
    (30, "document_watch: 文档更新监视 document_watch + document_sync_run"),
    (31, "crawl_runs: 每轮抓取/入库统计"),
    (32, "watch_space: document_watch.space_id（数据源归属知识空间）"),
]
