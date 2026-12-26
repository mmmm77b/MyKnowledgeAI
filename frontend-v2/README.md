# MyKnowledgeAI 新前端（迁移中）

Vite + React 19 + TypeScript + Tailwind 4 + Radix + TanStack Query 的知识工作台。

## 开发 / 构建

```powershell
cd frontend-v2
npm install
npm run dev          # 本地开发
npm run gen:api      # 从 openapi.json 重新生成 src/api/schema.d.ts
npm run build        # 输出到 ../frontend/v2/
```

- 开发地址：`http://127.0.0.1:5173/`，默认进入 `#/knowledge`
- 构建产物地址：`http://127.0.0.1:5500/v2/index.html#/knowledge`
- 旧前端（`frontend/*.html`）在迁移期间保持可用，不被替换。

## 目录

- `src/api/client.ts`：openapi-fetch 客户端（兼容旧前端的 `mkai_api` / `?api=` / `MKAI_API_BASE`）
- `src/api/types.ts`：后端返回体的 TS 视图类型
- `src/app/nav.ts` + `AppShell.tsx`：配置驱动的导航与统一外壳
- `src/components/ui.tsx`：Button / Badge / Input / Skeleton / EmptyState / MarkdownContent
- `src/pages/KnowledgePage.tsx`：知识库三栏工作台（空间 / 文档列表 / 详情 笔记·原文·分块）
- `src/pages/PlaceholderPage.tsx`：尚未迁移页面的占位与旧版入口
