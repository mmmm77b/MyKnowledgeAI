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
