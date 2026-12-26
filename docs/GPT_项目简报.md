# MyKnowledgeAI · GPT 项目简报（可复用）

> 给 GPT API 做架构咨询时的固定背景。每次只贴相关部分，别贴仓库全文。

## 项目定位
本地优先的个人 AI 知识中枢（第二大脑 + 自动化），不是 SaaS。数据、模型尽量在本机。

## 当前状态（2026-12-26）
- 后端：FastAPI + SQLite（FTS5 + sqlite-vec）+ Ollama/bge-m3。
- 数据能力：14 个热点采集源可配 `kb_space_id` 直连知识空间（不经候选池）；URL/GitHub 数据源走 `document_watch` 定时同步；文档 → 分块 → 向量 → 笔记；文档详情、chunk 预览、更新监视、健康度。
- 检索问答：关键词+向量混合检索、重排、带 `[n]` 引用；单文档 source-chat；来源范围限定。
- 其他已有：ReAct Agent / 多 Agent、简化 automations + automation_runs、MCP、学习讲解/计划、长期记忆 memories、反馈。
- 新前端：`frontend-v2/`，Vite + React 19 + TS + Tailwind 4 + Radix + TanStack Query + openapi-fetch；首期已上三栏知识库工作台（只读），旧前端保留。
- 规模/基线：API 126 paths、schema v32、pytest 860 passed、node:test 121 passed。
- 当前提交：`36ba1d3`（新前端首期）。

## 约束
- 不推倒现有后端/数据；SQLite 单机可跑优先。
- 本地优先、单用户、API 预算有限；批量处理用本地模型，不烧 API。
- 先复用成熟开源代码/库，再考虑自写。
- 写外部系统的动作必须有人工确认；可撤销/可审计。
- UX 优先，但不要堆页面。

## 参考项目（已调研）
- Open Notebook（MIT）：来源/笔记/对话、引用、source chat、transformations。
- Onyx：50+ 数据源连接器、混合索引、agentic RAG。
- Khoj（AGPL，维护模式）：自动化、自定义 Agent、多源索引。
- LibreChat（MIT）：消息操作、Agent 工具调用/审批、定时会话。
- 其他可参考：Mem0 / Letta / Zep（记忆层），n8n / Activepieces / Windmill（自动化编排）。
