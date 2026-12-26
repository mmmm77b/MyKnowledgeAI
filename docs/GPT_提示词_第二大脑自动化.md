# 给 GPT 的提示词：第二大脑 + 自动化

> 复制下面分隔线之间的内容发送给 GPT API。已包含背景，不需要再贴仓库。

---

你是我的个人 AI 系统架构顾问，不是编码执行者。请只给判断、取舍和验收标准，不要写完整代码，不要复述我的背景。

【项目现状】
MyKnowledgeAI 是本地优先的个人 AI 知识中枢（第二大脑 + 自动化），不是 SaaS。后端 FastAPI + SQLite（FTS5 + sqlite-vec），本地 Ollama / bge-m3，单用户。
已有：
- 14 个热点采集源可配置 kb_space_id 直连知识空间；URL/GitHub 数据源有定时同步（document_watch）；文档 → 分块 → 向量 → 笔记。
- 关键词+向量混合检索、重排、[n] 引用问答、单篇文档深聊。
- ReAct Agent / 多 Agent、简化 automations + automation_runs、MCP、学习讲解/计划、长期记忆 memories、反馈。
- 新前端 frontend-v2：Vite + React + TS + Tailwind + Radix + TanStack Query，首期三栏知识库工作台只读；旧前端保留。
- 规模：API 126 paths，SQLite schema v32，pytest 860 passed，node:test 121 passed，当前提交 36ba1d3。

【我真正想要的】
不是再堆一个知识库页面，而是第二大脑 + 自动化：
自动捕获 → 分层记忆 → 自动连接/整理 → 主动提醒 → 自动行动 → 反馈沉淀。
其中记忆应包含：原始材料、知识（摘要/笔记/主题）、个人记忆（偏好/目标/项目/人物/决策/事件）、行动（任务/计划/产出）。
约束：不推倒现有后端/数据；本地优先、单用户；API 预算有限，批量处理走本地模型；先复用成熟开源；写外部系统的动作必须人工确认、可审计；UX 优先但不堆页面。

【这次只咨询 4 个问题】
1. 最小数据模型：在现有 documents/chunks/spaces/memories/automations 之上，要实现第二大脑还需要哪些实体/表/关系？MVP 先建哪些（最多 5 个），哪些后置？给关键字段和理由；说明怎么自动沉淀、去重、可撤销。
2. 自动化引擎：给一个本地单用户、可验证的最小模型（trigger / condition / action / approval / log）。应该复用现有 APScheduler + automations，还是引入现成开源（n8n / Activepieces / Windmill / 其他）？说明理由与成本，尽量少加服务。
3. 首个闭环：从「每日/每周简报」「对话自动沉淀个人记忆」「目标相关主动提醒」中选 1 个，为什么？给出流程和 3–5 条验收标准。
4. 实施顺序：3–5 步，每步可独立验证，尽量少改后端，并说明每步的用户可见价值。

【输出要求】
中文；1200 字以内；按 1–4 编号；不要贴大段代码；给取舍时明确推荐一个。信息不足只列最多 3 个关键问题，不要泛泛而谈。

---
