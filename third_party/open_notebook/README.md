# Open Notebook（上游参考 / 部分集成）

- 上游：https://github.com/lfnovo/open-notebook
- 固定提交：`5e63075`（2026-12-26 浅克隆）
- 许可：MIT（见同目录 LICENSE）

## 本仓库已使用

- `prompts/source_chat/system.jinja`：原样保存，便于后续对照/二次开发。
- 后端 `backend/rag_sevice.py` 的 `SOURCE_CHAT_TEMPLATE` 基于该提示词改写：
  适配 MyKnowledgeAI 的 `[n]` 引用格式与已有提示注入防护。
- 前端文档详情「就这篇提问」入口：只选中当前文档走 `/chat` 的 `document_ids` 范围，
  后端检测到单一文档范围时自动使用单篇深聊提示词。

未直接拷贝其 Next.js / SurrealDB / LangChain 运行时；那些栈与现有 FastAPI + SQLite
应用不兼容。后续只按功能逐块移植，不整包替换。
