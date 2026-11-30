# MyKnowledgeAI

个人 AI 知识中枢项目。

## 项目目标

构建一个本地优先、支持云端和本地大模型的 AI 知识管理系统。

## 核心功能

- 知识库管理
- 文档解析
- RAG 知识检索
- AI Agent
- MCP 工具连接
- 多端访问

## 项目结构

```
MyKnowledgeAI/
├─ backend/      # Python 后端、LangGraph、RAG、API 接口
├─ frontend/     # Web 前端页面
├─ docker/       # Docker Compose、容器配置
├─ docs/         # 项目说明、开发文档
├─ data/         # 知识库数据
│  ├─ raw/       #   知识库原始文件
│  └─ vector/    #   向量库数据
├─ scripts/      # 批量处理、导入导出脚本
├─ .gitignore    # Git 忽略文件
└─ README.md     # 项目介绍
```

> 当前仓库只有目录骨架，各目录内暂无代码。
> 空目录靠 `.gitkeep` 占位，Git 才能保留它们；写代码后可以删掉。

## 目录职责约定

| 目录 | 放什么 | 不放什么 |
| --- | --- | --- |
| `backend/` | API 路由、RAG 检索、LangGraph 编排、模型调用 | 前端资源、原始文档 |
| `frontend/` | 页面、样式、交互脚本 | 业务算法 |
| `docker/` | Dockerfile、compose、nginx 等容器配置 | 应用代码 |
| `docs/` | 架构说明、接口文档、开发记录 | 运行时数据 |
| `data/raw/` | 待入库的原始文档（pdf/md/docx…） | 生成的索引 |
| `data/vector/` | 向量库 / 索引文件 | 原始文档 |
| `scripts/` | 批量导入、导出、清洗等一次性脚本 | 被接口复用的业务逻辑 |

## 环境准备

```bash
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash；PowerShell 用 .venv\Scripts\Activate.ps1
```

`data/` 下的原始文档与索引默认不进版本库（见 `.gitignore`），只保留目录占位。
