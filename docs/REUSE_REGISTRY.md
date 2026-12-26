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

## 功能 × 现成项目复用评估（2026-12-25 重新审视）

> 数据为 2026-12-25 GitHub API stars / license（约数）。「建议」是工程判断：直接替换前必须用现有测试/评估集兜底。

| 功能 | 当前自研 | 现成可复用 | 许可 / 热度 | 建议 |
|---|---|---|---|---|
| RSS/Atom 解析 | `feeds.parse_feed` 手写 ElementTree | [`feedparser`](https://github.com/kurtmckee/feedparser) | 2.5k★，BSD 系（GitHub 标 NOASSERTION） | ✅ **已换 2026-12-25**：feedparser 6.0.14，保留 `RawItem` 接口 |
| 网页正文抽取 | `feeds.html_to_main_text` 手写 readability-lite | [`trafilatura`](https://github.com/adbar/trafilatura) | 7.4k★，Apache-2.0 | ✅ **已换 2026-12-25**：trafilatura 2.4.0，失败/太短回退自研提取，保留降级链 |
| PDF/Office 解析 | pypdf/pdfplumber/python-docx + OCR | [`docling`](https://github.com/docling-project/docling) / [`markitdown`](https://github.com/microsoft/markitdown) | 72k★ MIT / 204k★ MIT | 评估后暂不采用：markitdown 需额外 extra（docx 缺依赖），现有链路更全；docling 依赖太重 |
| 语义分块 | `chunking.py` / `chunk_service.py` | [`chonkie`](https://github.com/feyninc/chonkie) | 4.9k★，MIT | ✅ **已换 2026-12-25**：`split_text_semantic` 优先 chonkie SemanticChunker（bge-m3 适配器），失败回退自研；结构切片保留 |
| 重排 | LLM listwise qwen3:8b | [`FlashRank`](https://github.com/PrithivirajDamodaran/FlashRank) | 1k★，Apache-2.0 | 评估后暂缓：模型需首次下载，且会改变“LLM 失败原样返回”契约 |
| 向量库 | sqlite-vec / pgvector | [`qdrant`](https://github.com/qdrant/qdrant) | 36k★，Apache-2.0 | 规模/多机需求再换，当前不动 |
| RAG 编排 | 自研 `rag_sevice` + `hybrid_search` | [`llama_index`](https://github.com/run-llama/llama_index) / [`langchain`](https://github.com/langchain-ai/langchain) | 53k★ MIT / 151k★ MIT | 不整框架重写（评估集已调优） |
| Agent | LangGraph StateGraph（已用） | `pydantic-ai` / `smolagents` / `CrewAI` | 22k/31k/62k★ | 已复用 LangGraph；不换 |
| MCP Server/Client | 官方 `mcp` SDK | [`fastmcp`](https://github.com/PrefectHQ/fastmcp) | 29k★，Apache-2.0 | 可选：用 FastMCP 简化工具定义；当前 SDK 可用 |
| 定时调度 | 自写 asyncio scheduler | [`APScheduler`](https://github.com/agronholm/apscheduler) | 7.8k★，MIT | ✅ **已换 2026-12-25**：AsyncIOScheduler 每 20s tick；状态仍存 scheduler_state，保留重启补抓语义 |
| 限流 | 自写 ratelimit 滑窗 | [`slowapi`](https://github.com/laurentS/slowapi) | 2k★，MIT | 可换；需确认多 worker/Redis 语义 |
| 认证 | 自签 JWT + pbkdf2 | [`Authlib`](https://github.com/authlib/authlib) / [`fastapi-users`](https://github.com/fastapi-users/fastapi-users) | 5.5k★ BSD-3 / 6.3k★ MIT | 部分复用：fastapi-users 15.0.5 `PasswordHelper` 做 Argon2 哈希（老 PBKDF2 兼容，登录自动升级）；整站 router 不采用（维护模式/SQLAlchemy async） |
| 通知/推送 | 站内通知 + smtplib | [`Apprise`](https://github.com/caronc/apprise) | 18k★，BSD-2 | ✅ **已接 2026-12-25**：`backend/apprise_notify.py`，`MKAI_APPRISE_URLS` 配置才启用，站内通知落库后异步推送 |
| Markdown 渲染 | 自写文本渲染 | [`marked`](https://github.com/markedjs/marked) + [`DOMPurify`](https://github.com/cure53/DOMPurify) | 18.4.4 MIT / 3.5.2 Apache-2.0+MPL-2.0 | ✅ 已 vendor 2026-12-26：`frontend/vendor/marked.umd.js` + `purify.min.js`，回答 Markdown 渲染 + XSS 清洗 |
| 上传拖拽 | 原生 input multiple | [`Dropzone`](https://github.com/dropzone/dropzone) | 6.3.5 MIT | ✅ 已 vendor 2026-12-26：只接管拖拽/校验，addedfiles→uploadFiles，保留原汇总 |
| 评估 | 自写 `scripts/eval_*.py` | [`ragas`](https://github.com/vibrantlabsai/ragas) / [`deepeval`](https://github.com/confident-ai/deepeval) | 16.7k★ Apache / 20.4k★ Apache | 可选：补生成质量；当前固定集保留 |
| 网页搜索 | 自写 DuckDuckGo HTML 正则 | [`ddgs`](https://github.com/deedy5/ddgs) / [`searxng`](https://github.com/searxng/searxng) | 9.16.1 MIT / 41k★ AGPL-3.0 | ✅ **已换 2026-12-25**：`web_search.search` 优先 `DDGS().text()`（多搜索后端），失败回退旧 HTML 解析；SearXNG 自托管仍候选 |
| 抓取/重试 | curl_cffi + FlareSolverr + tenacity（已用） | Crawlee / Crawl4AI | — | 已采用免费开源组合；Crawlee 线程池不兼容已弃 |
| 文档更新监视 | 无（新增） | [`AnythingLLM`](https://github.com/Mintplex-Labs/anything-llm) watched-document sync + GithubRepoLoader | MIT | ✅ **已搬 2026-12-25**：`document_watch.py` 状态机 + `document_watch/document_sync_run` 表；内容变新增版本文档 |
| 数据源自动收录 | 无（新增 source.auto_ingest） | [`RAGFlow`](https://github.com/infiniflow/ragflow) Data Source 同步 / [`Dify`](https://github.com/langgenius/dify) 数据源 | Apache-2.0 | 参考「连接→关联→刷新间隔→自动解析」；最小版：source.auto_ingest，默认关、每轮前3条 |

**落地进度**：① `feedparser` ✅ → ② `trafilatura` ✅ → ③ `chonkie` ✅ → ④ `APScheduler` ✅ → ⑤ `ddgs` ✅。其余保持现状，避免推翻已有检索/Agent 评估成果。
| 数据源→知识库同步 | document_watch（URL/GitHub watch）+ sources.kb_space_id（采集源直连空间，跳过 items 收录流程） | [`AnythingLLM`](https://github.com/Mintplex-Labs/anything-llm) watched-document sync；[`RAGFlow`](https://github.com/infiniflow/ragflow) Data Source 自动解析/刷新 | MIT / Apache-2.0 | ✅ 2026-12-26：document_watch 加 space_id；POST /watches/url 首同步建文档+后续版本；UI 数据源→知识库 |
| 单篇文档深聊（source chat） | 自写 PROMPT_TEMPLATE | [`Open Notebook`](https://github.com/lfnovo/open-notebook) prompts/source_chat/system.jinja | MIT · 上游 5e63075 | ✅ 2026-12-26：third_party/open_notebook 存原件；rag_service.SOURCE_CHAT_TEMPLATE 改写为 [n] 引用；文档详情「就这篇提问」 |
| 新前端工作台（Vite+React+TS） | 10 份手写 HTML + 原生 JS | [`Open Notebook`](https://github.com/lfnovo/open-notebook) / [`Onyx`](https://github.com/onyx-dot-app/onyx) / [`Khoj`](https://github.com/khoj-ai/khoj) 前端架构 | MIT / 各自许可 | ✅ 2026-12-26：Vite 8 + React 19 + TS + Tailwind 4 + Radix + TanStack Query + openapi-fetch；三栏知识库页首期 |
