# 可复用组件与方案索引

> 开发前先查这里，避免重复实现。新增可复用模块时只更新对应行；本表不是 API 全量文档，接口以代码和 `docs/项目框架.md` 为准。

## 后端

| 能力 | 入口 | 用途 / 备注 |
|---|---|---|
| 混合检索 | `backend/hybrid_search.py`：`hybrid_search(...)`、`_allowed_document_ids(...)` | 关键词 + 向量 RRF + LLM 相关性门控/重排；支持 metadata / 发布时间过滤与用户隔离 |
| 学习讲解与计划 | `backend/learning.py`：`build_lesson`、`build_plan`、`review_plan`、`mastery`、`record_attempt`、`save_plan` | 分级讲解、自测题、掌握度、复习建议、学习计划与进度 |
| Agent | `backend/agent.py`：`run_agent`、`plan_task`、`TOOLS`、`MCP_TOOLS` | ReAct 多步执行、任务规划、工具注册；新增工具走 `TOOLS` / `Tool` 接口 |
| Agent 运行记录 | `backend/agent_runs.py`：`record_run`、`list_runs`、`get_run`、`stats` | 成功/失败状态、步骤、耗时、评估统计 |
| 会话记忆 | `backend/session_store.py` | 多轮对话历史、会话 CRUD |
| LLM 调用 | `backend/llm.py`：`chat_with_llm`、`chat_with_llm_stream`、`chat_with_tools` | 本地 Ollama / OpenAI 兼容；不要直接绕过统一入口 |
| 应用设置 | `backend/app_settings.py`：`use_rerank`、`snapshot` | 设置页开关与阈值；读取优先级 env > 文件 > 默认 |
| 数据库与迁移 | `backend/database.py`：`get_connection`、`init_db`、`MIGRATIONS` | SQLite 迁移在 `MIGRATIONS` 追加版本；Postgres 同步 `backend/pg_schema.py` |
| 认证与用户隔离 | `backend/auth.py`；`main.py` 的 `_uid(request)` | 多用户数据过滤；不要绕过 `user_id` 条件 |
| 评估脚本 | `scripts/eval_retrieval.py`、`scripts/eval_agent.py` + `data/*eval_set.json` | 检索/Agent 固定评测；支持 `--json` |

## 前端

| 能力 | 入口 | 用途 / 备注 |
|---|---|---|
| 应用外壳与导航 | `frontend/js/shell.js` | 统一侧边栏、token、fetch 包装、API base 识别 |
| API client | `frontend/js/api.js` | `apiGet` / `apiPost` 等公共请求封装 |
| 来源直达文档 | `frontend/js/source-links.js` | `documentUrl` / `documentIdFromSearch` 纯函数 |
| 极简主题 | `frontend/css/minimal-theme.css` | 全站共享设计 token、焦点、响应式 |
| 页面脚本 | `frontend/js/*.js` | 按页拆分；改资源后同步 `?v=` 缓存号与静态断言测试 |

## 测试与复用习惯

- 数据库测试用 `tests/conftest.py` 的 `test_db` fixture（自动隔离临时库）。
- 新增前端行为：优先补 `tests/frontend/*.test.mjs` 的静态/纯逻辑断言；必要时用隔离临时库 + 无头 Edge 验证。
- 新功能先找上述模块扩展；确实没有复用点再新建，并在本表登记。

## 技术选型候选池（用户 2026-12-25 提供）

> 原则：**能复用就复用，减少消耗**。候选技术不强制引入；先看现有实现是否满足，确有必要时再评估兼容性、迁移成本与维护成本。

| 类别 | 候选 | 当前策略 |
|---|---|---|
| 前端 | React、Vue、Next.js | 当前原生 HTML/JS 无构建；暂不迁移，复杂新页面再评估 |
| UI 组件 | Ant Design、Element Plus、Shadcn UI | 仅在选用对应前端框架时复用；当前沿用 `minimal-theme.css` |
| 数据库 | MySQL、PostgreSQL、SQLite | 当前 SQLite 默认、PostgreSQL 可选；不引入 MySQL 以减依赖 |
| 缓存 | Redis | 已可选（限流/队列），保持可选 |
| 搜索引擎 | Elasticsearch、Meilisearch | 当前 SQLite FTS5；规模/需求上来再评估 |
| 文件处理 | PyMuPDF、Pillow | 先复用现有解析/OCR 模块，新增能力时再按需引入 |
| 身份认证 | Keycloak、Auth.js | 当前自签 JWT + 密码哈希；有 SSO/外部身份需求再评估 |
| AI 应用 | LangChain、LlamaIndex | 当前自有 RAG/检索链路；不为了框架重写 |
| Agent | LangGraph、CrewAI | 当前已用 LangGraph StateGraph；不换 CrewAI |
| 向量数据库 | Qdrant、Milvus、Weaviate | 当前 sqlite-vec / pgvector 可选；规模/多机需求再评估 |
| 工作流 | n8n、Dify | 当前 automations + 内部任务；有可视化编排需求再评估 |
| 部署 | Docker、Nginx、Caddy | 当前 Docker Compose + Nginx；Caddy 仅备选 |
| 监控 | Prometheus、Grafana | 当前 `/metrics` 进程内计数；需要集中监控时再接 |
