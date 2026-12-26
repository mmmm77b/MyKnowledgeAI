# MyKnowledgeAI

[![tests](https://github.com/mmmm77b/MyKnowledgeAI/actions/workflows/test.yml/badge.svg)](https://github.com/mmmm77b/MyKnowledgeAI/actions/workflows/test.yml)
[![license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

> 本地优先的 **AI 技术热点采集 + 个人知识库**。
> 自动从多个源抓取 AI 热点，值得看的收录进来，AI 先替你读一遍、讲一遍，之后随时提问。

---

> **新前端（默认入口）**：`http://127.0.0.1:5500/v2/index.html#/knowledge` —— Vite + React + TS 三栏知识工作台；旧页面暂保留。

## 文档导航

| 文档 | 内容 | 什么时候看 |
|---|---|---|
| **本文件** | 项目定位、功能清单、快速开始、路线图 | 第一次接触 |
| [AGENTS.md](AGENTS.md) | **AI 编程总规则：复用优先、最小改动、Token 控制、验证与交付规范** | 接手/写代码前先读 |
| [docs/REUSE_REGISTRY.md](docs/REUSE_REGISTRY.md) | 可复用组件与方案索引 | 开发前查重 |
| [docs/项目总览.md](docs/项目总览.md) | **一页总览：已实现 / 未实现 / 未来期望** | 想快速知道全貌 |
| [docs/长期总目标.md](docs/长期总目标.md) | **用户确认的长期章程：V1–V5 路线、每轮规范与开发原则** | 接手前先读 |
| [docs/项目框架.md](docs/项目框架.md) | 分层架构、三条数据流、表结构、接口清单、性能基线 | 要改代码 |
| [docs/架构演进.md](docs/架构演进.md) | 现状 vs 目标架构图、逐模块差异、演进分段、决策分支 | 规划方向 |
| [docs/交接文档.md](docs/交接文档.md) | 代码地图、设计决策与原因、踩坑记录、技术债、待办 | **接手项目必读** |
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录（Keep a Changelog 格式） | 想看版本做了什么 |

---

## 这个项目要解决什么

每天 AI 领域的信息量远超个人能读的量。真正想要的不是"再多一个 RSS 阅读器"，而是：

1. **自动发现** —— 不用一个个网站刷，定时把多个源的 AI 内容抓回来
2. **自动筛选** —— 多个源都在说的事才叫热点，单源刷屏不算
3. **先替我看一遍** —— 值得的收录进来，AI 生成摘要 + 知识点 + 讲解
4. **随时能问** —— 看过的东西都存在本地，提问时能检索到、能给出引用
5. **数据不出本机** —— 模型和数据都在本地跑（Ollama）

---

## 已经能用的功能

| 能力 | 状态 | 说明 |
|---|---|---|
| 多源抓取 | ✅ | Hacker News / arXiv / 量子位 / 雷锋网 / CSDN 热榜 / GitHub Trending / InfoQ / HelloGitHub / OpenAI News / Google DeepMind Blog / AWS ML Blog / Google AI Blog / TechCrunch AI / MIT Technology Review |
| 源自动降级 | ✅ | 一个源配多个后端，主后端失败自动切备用 |
| 去重 | ✅ | 同源二次抓取新增 0 条 |
| 热点打分 | ✅ | 多源佐证 + 互动量 + 时效，按源归一化，单源配额 1/3 |
| 定时抓取 | ✅ | 进程内调度，可配间隔（5–1440 分钟），重启自动补跑 |
| 前端管理抓取 | ✅ | 增删源、开关、改关键词、调权重，保存即生效 |
| 结构化笔记 | ✅ | 摘要 / 解决什么问题 / 知识点 / 老师式讲解 / 标签 |
| 正文抽取降级 | ✅ | 本地抓取 → Jina 渲染（可选）→ 手动粘贴兜底 |
| 知识入库 | ✅ | 切片 → 向量 → 存 SQLite |
| RAG 问答 | ✅ | 基于本地知识库回答 + 引用片段；可按资讯发布时间筛选近 24 小时 / 7 天 |
| **知识库浏览 / 删除** | ✅ | 列表带笔记摘要和标签，点开看笔记，原文折叠，硬删级联清片段 |
| **引用直达原文** | ✅ | 问答回答的来源片段显示编号、文档标题和正文，可点「查看原文档」跳到知识库对应文档自动展开；不再展示易误读的原始融合分；文档已删除时有提示 |
| **学习讲解与自测** | ✅ | 知识库页输入主题选难度（入门/进阶/高阶各有讲解策略），生成分级讲解、要点和 3 道带解析的选择题，来源可点回原文档；答题记录与掌握度统计保存到数据库；按掌握度给出复习建议；可生成循序渐进的学习计划并勾选步骤记录进度 |
| 流式输出 | ✅ | 边生成边显示，首字约 4 秒 |
| 上传 .txt / .md / .pdf / .docx / .srt / .vtt / .html / .htm | ✅ | 都能解析入库（PDF 用 pypdf，docx 用 python-docx，字幕转带时间戳文本，本地 HTML 提取标题/正文并剥离 script/style；PDF 默认最多解析 200 页、OCR 最多 20 页且按逐页文本量只 OCR 缺文本页，`MKAI_MAX_PDF_PAGES`/`MKAI_MAX_OCR_PAGES` 可调，超限会在文本尾部注明） |
| 文档更新监视 | ✅ | 有原链接的文档可开「监视更新」：30 分钟检查，内容变自动新增一篇文档（原文档不动）；GitHub 项目可订阅 Releases；连续失败 5 次自动停 |
| **混合检索** | ✅ | 关键词 + 向量双路召回，RRF 融合 + LLM 相关性门控/重排（只保留能直接回答的候选，无相关返回空；`MKAI_RERANK=0` 可关） |
| **多轮对话** | ✅ | 会话记忆（sessions/messages），能追问上下文 |
| **Agent 工具调用** | ✅ | LangGraph StateGraph ReAct，可调 search_kb / fetch_url / summarize / web_search + MCP |
| **收录状态落库** | ✅ | 状态存 DB，多 worker 不丢、重启可恢复 |
| 环境体检 | ✅ | `scripts/doctor.py` 一条命令排查环境 |

---

## 开源复用（2026-12-25）

> 原则：能复用就复用，减少消耗。完整评估（候选/许可/热度/是否采用）见 [docs/REUSE_REGISTRY.md](docs/REUSE_REGISTRY.md)。

| 能力 | 复用的现成项目 | 许可 | 用在 |
|---|---|---|---|
| RSS/Atom 解析 | feedparser 6.0.14 | BSD 系 | `feeds.parse_feed` |
| 网页正文抽取 | trafilatura 2.4.0 | Apache-2.0 | `feeds.html_to_main_text`（失败回退自研） |
| 语义分块 | chonkie 1.7.0 | MIT | `chunking.split_text_semantic`（bge-m3 适配器） |
| 定时调度 | APScheduler 3.11.4 | MIT | `scheduler.AsyncIOScheduler` |
| 抓取指纹 / 反爬 | curl_cffi 0.17.1 + FlareSolverr（自托管可选） | MIT / MIT | `feeds.get_session` / `MKAI_FLARESOLVERR_URL` |
| 抓取重试 | tenacity 9.2.1 | Apache-2.0 | `retry_runner.run_with_retry` |
| 通知 | Apprise 2.4.0 | BSD-2 | `apprise_notify.py`（`MKAI_APPRISE_URLS`） |
| 密码哈希 | fastapi-users 15.0.5 `PasswordHelper` | MIT | `auth.hash_password`（Argon2，兼容旧 PBKDF2） |
| Agent | LangGraph 1.3.5 | MIT | `agent.py` StateGraph |

（另有 FastAPI / sqlite-vec / pgvector / pypdf / pdfplumber / python-docx / yt-dlp / httpx / mcp 等既有复用。）

---

## 快速开始

### Electron 桌面端（Windows，推荐）

打包好的安装包：`desktop/dist/MyKnowledgeAI Setup 0.1.0.exe`（约 170 MB），双击安装即可——
**用户不需要装 Python / Node**，后端已用 PyInstaller 打成 exe 一起装进安装目录。

装好后：

- 双击 `MyKnowledgeAI` 图标 → 独立窗口启动（不是浏览器标签页），后端自动起在随机空闲端口
- **数据目录**：打包版 = `%APPDATA%\MyKnowledgeAI\data\`（`knowledge.db` / `uploads/` / `logs/`，**卸载不删**）；
  开发态用项目 `data/`；可用 `MKAI_DATA_DIR` 覆盖。老版本若安装目录旁已有 `data/knowledge.db`，会自动继续用那个（数据不丢）
- **托盘图标**：关闭窗口 = 最小化到托盘（不退出）；右键托盘 → 显示 / 打开数据目录 / 开机自启 / 退出
- **系统通知**：站内通知（定时研究/自动化完成）→ Windows 通知；可选 SMTP 邮件推送（环境变量配置，失败不影响站内通知；设置页「系统」可查看脱敏状态并发送测试邮件）
- **拖拽上传**：把文件拖进窗口 → 直接进知识库
- **全局快捷键**：`Ctrl+Shift+Space` 唤起窗口并聚焦提问框
- **离线可用**：没装/没起 Ollama 时 → 检索降级为关键词检索、问答返回检索结果直出（不报错），
  笔记/热点/知识库管理照常可用；托盘提示「离线模式」
- **首次启动引导**：没检测到 Ollama 会弹通知 + 引导弹窗（说明离线降级 + 一键打开 ollama.com 下载页）

开发 / 重新打包（在 `desktop/` 下）：

```bash
npm install                         # 装 electron + electron-builder
npm start                           # 开发态直接跑（用项目 .venv 的 python）
.venv\Scripts\python.exe desktop\build_backend.py   # 1) 打后端 exe → desktop/backend-dist/
npm run dist                        # 2) 打 NSIS 安装包 → desktop/dist/
```

> 注意：Windows 上如果环境里设了 `ELECTRON_RUN_AS_NODE=1`，Electron 会以 Node 模式跑、`app` 变 undefined。
> 启动前 `Remove-Item Env:ELECTRON_RUN_AS_NODE` 即可。
> 安装包未签名（无证书），SmartScreen 可能提示「未知发布者」——选「更多信息 → 仍要运行」。

### 网页版（Windows 一键启动）

完成下方首次环境安装后，有两种方式：

- 双击**桌面上的 `MyKnowledgeAI` 快捷方式**（已创建；换机器可执行 `powershell -ExecutionPolicy Bypass -File scripts\create_shortcut.ps1` 重建）
- 或直接双击项目根目录的 **`桌面启动.bat`**

启动器会拉起后端（:8000）和前端（:5500），并默认打开 **React 新前端工作台**（`http://127.0.0.1:5500/v2/index.html#/knowledge`）；已经在跑的服务会复用，不会重复启动。终端会同时打印旧版问答/知识库入口，旧页面暂保留。关闭窗口或按 Ctrl+C 会停止本次启动的服务。需要 Ollama 已运行、且已下载下方模型（没检测到 Ollama 时会提示，但页面仍能打开）。

### 1. 环境

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows PowerShell
pip install -r requirements.txt
```

需要本地已安装 [Ollama](https://ollama.com)，并拉好两个模型：

```bash
ollama pull qwen3:8b        # 对话 / 生成
ollama pull bge-m3          # 向量化（1024 维）
```

> 推荐加 `keep_alive` 让模型常驻，否则空闲 5 分钟卸载，下次首调要等 20 秒。
> 代码里已经默认带 `keep_alive: 24h`。

### 2. 启动后端

```bash
uvicorn backend.main:app --reload
```

访问 <http://127.0.0.1:8000/docs> 可以看到全部接口。

### 3. 启动前端

用 VS Code 的 Live Server 打开 `frontend/index.html`（默认 `:5500`），或者：

```bash
python -m http.server 5500 --directory frontend
```

### 4. 用起来

| 页面 | 地址 | 干什么 |
|---|---|---|
| 问答 | `http://127.0.0.1:5500/index.html` | 基于知识库提问 |
| **知识库** | `http://127.0.0.1:5500/library.html` | 看已收录内容、读笔记、删除；语义搜索结果显示来源与发布时间并可直达文档；上传 / 视频 / 导出 |
| 热点榜 | `http://127.0.0.1:5500/hotspots.html` | 看今天有什么值得读的；显示入库覆盖率，可逐条或勾选多条后顺序收录 |
| 抓取设置 | `http://127.0.0.1:5500/sources.html` | 改抓哪些源、关键词、权重、定时 |
| ReAct Agent | `http://127.0.0.1:5500/agent.html` | 让 Agent 自己调工具多步推理（看 steps 轨迹） |
| 登录 | `http://127.0.0.1:5500/login.html` | 开了 `MKAI_AUTH=1` 时的登录/注册页 |

### 5. 跑测试

```bash
.venv\Scripts\python.exe -m pytest tests -q
```

339 个用例，不依赖网络和 Ollama（完全离线）。改了后端代码建议先跑一遍。

推送到 `main` 或提 PR 时，GitHub Actions 会自动跑同一套检查（`.github/workflows/test.yml`）：pytest + 后端编译 + 前端 JS 语法；同时 `.github/workflows/docker.yml` 构建后端镜像做导入冒烟（`docker/build-push-action`，`push: false`，不推送镜像）。

### 6. 环境体检（跑不起来先跑这个）

```bash
.venv\Scripts\python.exe scripts\doctor.py
```

逐项检查 Python / 虚拟环境 / 依赖 / Ollama / 模型 / 采集源配置 / 数据库 / 端口，
每项给出「通过 / 警告 / 失败」，失败项会附上具体怎么修。退出码 0 = 没有失败项。

### 7. Docker 部署（可选）

```bash
docker compose up -d --build
# 浏览器打开 http://127.0.0.1:5500/index.html
```

- `backend`（`Dockerfile`，uvicorn :8000）+ `frontend`（nginx，:5500）
- 前置：宿主机有 Ollama（含 qwen3:8b + bge-m3）。容器通过
  `OLLAMA_HOST=http://host.docker.internal:11434` 连宿主机的 Ollama。
- **nginx 反代**：`docker/nginx.conf` 把 `/api/*` 反代到 `backend:8000`（同源）。
  前端 `shell.js` 会探 `/api/health`，通了就把 API 基地址切成 `/api` —— 浏览器只访问 `:5500` 一个入口。
- **Redis 队列**：compose 里多了 `redis`（redis:7-alpine）和 `worker`（`python -m backend.worker`）。
  backend 设了 `MKAI_REDIS_URL=redis://redis:6379/0` → 长任务（收录 / 抓取）`LPUSH` 进 `mkai:tasks`，worker `BRPOP` 取出来做。
  不设 `MKAI_REDIS_URL` → 还是原来的线程模式（单机默认不变）。
- **Postgres（可选）**：compose 里还有 `postgres`（postgres:16-alpine）；backend/worker 设了
  `MKAI_DB_URL=postgresql://mkai:mkai@postgres:5432/mkai` → 走 Postgres（`backend/pg_compat.py`）；不设 → SQLite（默认）。
  首次把 SQLite 数据搬过去：`docker compose exec backend python scripts/migrate_to_postgres.py`。
  （Postgres 没有 sqlite-vec 虚表 → 检索自动走全表余弦）
- `./data` 挂进 backend 容器（数据持久化）。
- 换 Ollama 地址：改 `docker-compose.yml` 里的 `OLLAMA_HOST`（或容器 env）。
- pip 源：`Dockerfile` 默认 `PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`（国内快），`--build-arg PIP_INDEX_URL=...` 可换。

---

## 一次完整的使用流程

```
热点榜看到值得读的内容
        │
        ├─ 点「收录」或勾选多条后「收录选中」
        │     ├─ 自动抓正文 ──▶ 切片 ──▶ 向量入库 ──▶ 生成笔记
        │     └─ 抓不到（如 CSDN 有验证码）──▶ 弹框粘贴正文 ──▶ 继续入库
        │
        └─ 之后在问答页问：「大模型部署显存怎么算？」
                              → 检索到这篇 → 带引用回答
```

---

## 架构

```
 前端（5 个页面，纯静态，无构建）
   index / hotspots / library / sources / agent
              │  HTTP :8000
   ┌──────────▼───────────────────────────┐
   │ backend/main.py   接口层              │
   └───┬──────────────────────┬───────────┘
       │                      │
   ┌───▼────────┐      ┌──────▼──────────┐
   │ 问答链路    │      │ 采集链路         │
   │ rag_sevice │      │ hotspot         │
   │ retryeval  │      │ adapters/feeds  │
   └───┬────────┘      │ extract         │
       │               │ scheduler       │
       │               └──────┬──────────┘
   ┌───▼──────────────────────▼───────────┐
   │ 能力层  llm / embedding / chunking    │
   └──────────────────┬───────────────────┘
   ┌──────────────────▼───────────────────┐
   │ 存储层  SQLite                        │
   │ documents / chunks / items / sources  │
   └──────────────────────────────────────┘
```

详细设计见 **[docs/项目框架.md](docs/项目框架.md)**（分层、数据流、表结构、接口清单、性能基线）。

---

## 目录结构

```
MyKnowledgeAI/
├─ backend/
│  ├─ main.py            FastAPI 入口，全部接口
│  ├─ database.py        SQLite 连接 / 建表 / 加列迁移
│  ├─ scheduler.py       定时抓取（asyncio 循环 + 状态落库）
│  ├─ hotspot.py         抓取编排 / 去重 / 打分 / 聚类
│  ├─ adapters.py        采集适配器（rss / hn / csdn / arxiv / html）
│  ├─ extract.py         正文抽取后端链（local → jina → 手动）
│  ├─ feeds.py           HTTP + RSS/Atom 解析 + HTML 抽正文
│  ├─ sources_config.py  采集源配置校验 + 原子写入
│  ├─ summarize.py       结构化笔记（调 Ollama）
│  ├─ chunking.py        结构切片（标题/段落优先，超长回退定长 300/50）
│  ├─ chunk_service.py   批量切片 → 向量 → 入库
│  ├─ embedding.py       bge-m3 向量化（批量 + keep_alive）
│  ├─ llm.py             Ollama 对话（普通 + 流式）
│  ├─ rag_sevice.py      RAG 问答组装
│  ├─ retryeval.py       向量检索（全表余弦）
│  └─ similarity.py      余弦相似度
├─ frontend/
│  ├─ index.html         问答页
│  ├─ hotspots.html      热点榜
│  ├─ library.html       知识库（列表 / 笔记 / 删除 / 上传 / 语义搜索 / 视频 / 导出）
│  ├─ sources.html       抓取设置
│  ├─ agent.html         ReAct Agent
│  ├─ css/style.css
│  └─ js/  app.js · hotspots.js · library.js · sources.js · agent.js · api.js
├─ data/
│  ├─ knowledge.db       SQLite（不进版本库）
│  └─ sources.json       采集源配置（进版本库，前端可改）
├─ scripts/
│  └─ hotspot_crawl.py   命令行抓取
└─ docs/
   ├─ 项目框架.md         架构与接口文档
   └─ 交接文档.md         接手必读
```

---

## 配置

### 采集源：`data/sources.json`

可以直接改文件，也可以在「抓取设置」页面上改（推荐，有校验和自动备份）。

```jsonc
{
  "id": "csdn",
  "name": "CSDN 热榜",
  "weight": 1.1,              // 影响热点排名
  "enabled": true,
  "backends": [
    {
      "impl": "csdn_hot",     // rss | hn_algolia | csdn_hot | arxiv_api | html_list
      "priority": 1,
      "page_size": 25,
      "pages": 2,
      "keywords": ["AI", "大模型", "Agent"]   // 留空 = 不过滤
    }
  ]
}
```

### 环境变量

| 变量 | 作用 | 必需 |
|---|---|---|
| `JINA_API_KEY` | 启用 Jina Reader 作为正文抽取的第二个后端 | 否 |
| `OLLAMA_HOST` | Ollama 地址（默认 `http://localhost:11434`）；Docker 里设 `http://host.docker.internal:11434` | 否 |
| `MKAI_RERANK` | 设为 `0` 关掉 LLM 重排（省时间） | 否 |
| `MKAI_RERANK_MAX_CANDIDATES` | 交给重排模型的候选上限（默认 12） | 否 |
| `MKAI_RERANK_TIMEOUT` | 重排调用超时秒数（默认 20；超时回退原顺序） | 否 |
| `MKAI_CRAWL_WORKERS` | 热点抓取并发源数（默认 3，合法 1–8；`1` 为顺序抓取） | 否 |
| `MKAI_FLARESOLVERR_URL` | 自托管 FlareSolverr 地址（如 `http://127.0.0.1:8191`）；配置后遇到 403/429/503 或 Cloudflare 挑战自动兜底一次 | 否 |
| `MKAI_BACKEND_RETRIES` | 单个源后端失败后的自动重试次数（tenacity，默认 2，0=不重试） | 否 |
| `MKAI_APPRISE_URLS` | 可选 Apprise 通知地址（逗号分隔，如 `tgram://bot/chat`）；不设只走站内通知/邮件 | 否 |
| `MKAI_WEB_SEARCH_BACKEND` | ddgs 文本搜索后端（逗号分隔，默认 duckduckgo,brave,startpage,mojeek,yahoo） | 否 |
| `MKAI_WEB_SEARCH_PROXY` | ddgs 搜索走代理（如 http://127.0.0.1:7897；内部写 DDGS_PROXY） | 否 |
| `MKAI_MAX_PDF_PAGES` | 单篇 PDF 最多解析的页数（默认 200；超出只在文本尾部注明未解析页数） | 否 |
| `MKAI_MAX_OCR_PAGES` | 扫描版 PDF 最多 OCR 的页数（默认 20；超出只在文本尾部注明未 OCR 页数） | 否 |
| `MKAI_LLM_BASE_URL` | 设了 → OpenAI 兼容 `/chat/completions`（DeepSeek / vLLM / LM Studio / OpenAI…）；不设 → Ollama | 否 |
| `MKAI_LLM_API_KEY` | OpenAI 兼容接口的 key | 否 |
| `MKAI_LLM_MODEL` | 用哪个模型（不设 → qwen3:8b） | 否 |
| `MKAI_LOG_LEVEL` | 日志级别（DEBUG/INFO/WARNING/ERROR） | 否 |
| `MKAI_AUTH` | 设为 `1` 开启登录鉴权（默认 0 = 单机不鉴权）；登录页 `login.html` | 否 |
| `MKAI_AUTH_SECRET` | JWT 签名密钥（不设会自动生成存 `data/.auth_secret`） | 否 |
| `MKAI_LOGIN_MAX_FAILS` / `MKAI_LOGIN_LOCK_SECONDS` | 登录失败限流：同一用户名连续失败阈值（默认 5）与锁定时长秒数（默认 600）；设了 `MKAI_REDIS_URL` 时多 worker 共享计数 | 否 |
| `MKAI_RATE_LIMIT` / `MKAI_RATE_WINDOW` | 限流（默认 120 次/60 秒/IP；0=关） | 否 |
| `MKAI_REDIS_URL` | 设了就把长任务（收录/抓取）丢 Redis 队列 `mkai:tasks`，由 `python -m backend.worker` 做；不设=线程（默认） | 否 |
| `MKAI_DB_URL` | 设了就用 Postgres（如 `postgresql://mkai:mkai@postgres:5432/mkai`）；不设=SQLite（默认） | 否 |
| `MKAI_SEMANTIC_CHUNK` | 设为 `1` → 语义分块（句子 + embedding 余弦阈值）；默认结构切片（标题/段落优先，超长回退定长 300/50，零模型负载） | 否 |
| `MKAI_SMTP_HOST` / `MKAI_SMTP_TO` | 通知邮件推送：SMTP 服务器与收件人（逗号分隔）；不设 = 不推邮件（只留站内通知） | 否 |
| `MKAI_SMTP_PORT` / `MKAI_SMTP_SSL` / `MKAI_SMTP_TLS` / `MKAI_SMTP_VERIFY_TLS` | SMTP 端口（默认 465 SSL / 587 STARTTLS）、加密开关与 TLS 证书校验（默认校验服务器证书与主机名；仅自签/内网调试可设 `MKAI_SMTP_VERIFY_TLS=0`） | 否 |
| `MKAI_SMTP_USER` / `MKAI_SMTP_PASSWORD` / `MKAI_SMTP_FROM` | SMTP 登录用户名、密码/授权码、发件人（默认同用户名）；密码不回显 | 否 |
| `MKAI_SMTP_TIMEOUT` | SMTP 连接超时秒数（默认 10） | 否 |
| `MKAI_AUTO_BACKUP_HOURS` | 定时自动备份间隔（小时，如 `24`）；不设/`0`=关闭；后台循环到期调用 `backup_now("auto")`，PG 模式跳过，状态见 `GET /db/status.auto_backup` | 否 |
| `MKAI_APPROVAL_TTL_DAYS` | Agent 待确认审批挂起有效期（天，默认 7）；决定时超期自动标记 expired 并拒绝执行，启动/手动清理也复用该值 | 否 |

### 定时抓取

界面上改，或调接口：

```bash
curl -X PUT http://127.0.0.1:8000/scheduler \
     -H "Content-Type: application/json" \
     -d "{\"enabled\": true, \"interval_minutes\": 30}"
```

---

## 性能实测（本机）

| 环节 | 数值 |
|---|---|
| 一次 RAG 问答（think=false） | 5.4 s |
| 流式首字延迟 | 4.2 s |
| 收录一篇 18 段的文章 | 35.6 s |
| 38 段批量向量化 | 7.2 s |
| 检索纯计算部分（39 条） | 8.3 ms |

瓶颈在模型推理，不在检索算法。详见文档第 12 节。

---

## 已知限制

| 限制 | 说明 |
|---|---|
| CSDN 文章页有验证码 | 已用「手动粘贴」兜底；配 `JINA_API_KEY` 可再自动一层 |
| 向量索引 | sqlite-vec（`chunk_vec` KNN）；PG 模式 pgvector（`embedding_vec` + hnsw）；都没就回退全表余弦 |
| 调度多进程 | 有 `crawl_lock` 表（DB CAS 锁），多 worker 只抓一份 |
| 上传格式 | .txt / .md / .pdf / .docx / .srt / .vtt / .html / .htm 均可（`doc_parse.py`）；旧版只支持 .txt |
| 测试覆盖 | 860 个 pytest 用例 + CI + 前端 JS 纯逻辑单测（node:test 121 个）；真 Ollama 调用 / DOM 交互未覆盖 |
| 限流 | 默认进程内滑窗；`MKAI_REDIS_URL` 设了走 Redis sorted set（多 worker 共享），挂了回退内存 |
| 分页 | `/documents` `/sessions` `/hotspots` `/automations` 都有 limit/offset；items 等没有 |
| 认证（可选） | `MKAI_AUTH=1` 开；注册/登录 JWT；数据按 user_id 隔离 |

---

## 接下来的计划

> 详细的验收标准和预估工时见 [docs/交接文档.md](docs/交接文档.md) 第 9 节。

| 优先级 | 事项 | 为什么要做 | 验收标准 |
|---|---|---|---|
| ✅ | 知识库页面（列表 / 详情 / 删除） | 已上线：`library.html` | 能浏览、看笔记、硬删级联清片段 |
| ✅ | 数据概览 | 已上线：`GET /stats` + 页面顶部卡片 | 文档数 / 片段数 / 今日新增 / 来源分布 |
| ✅ | pytest 关键路径测试 + CI | 已上线：860 个用例，GitHub Actions 自动跑 | 解析 / 去重 / 打分 / 切片 / 删除 / 抽取都有用例 |
| ✅ | 多轮对话 | 已上线：sessions/messages + 会话持久化 | 同一个会话内能追问 |
| ✅ | 混合检索 | 已上线：BM25 + 向量 RRF 融合 | 关键词 + 向量双路召回 |
| ✅ | ReAct Agent | 已上线：`backend/agent.py`（3 个工具） | 模型能调 search_kb / fetch_url / summarize |
| ✅ | 重排（rerank） | 已上线：qwen3:8b 相关性门控 + 重排（`MKAI_RERANK=0` 可关）；Agent / 知识库搜索 / MCP 共用 | 过滤无关候选并排序 |
| ✅ | sqlite-vec 向量索引 | 已上线：`chunk_vec` 虚表 + KNN | 万级 chunk 查询 < 200ms |
| ✅ | 定时任务多进程保护 | 已上线：`crawl_lock` 表 CAS 锁（多 worker 只跑一份） | — |
| ✅ | 数据导出 / 备份 | 已上线：`GET /export`（JSON）+ `/export/markdown` + `scripts/export_data.py` | 一键导出 JSON / Markdown |
| ✅ | 视频源（yt-dlp 字幕） | 已上线：`POST /videos/ingest` → 带时间戳文档；也支持上传 .srt/.vtt | YouTube 字幕 → 时间戳笔记 |
| ✅ | PDF / docx 解析 | 已上线：`doc_parse.py`（pypdf / python-docx） | 上传即解析入库 |
| ✅ | Docker 部署 | 已上线：`Dockerfile` + `docker-compose.yml` | 一条命令起全栈 |
| ✅ | 前端 UI 补齐 | 已上线：agent 页 + 上传/语义搜索/视频/导出入口 + shell.js 统一导航 | — |
| ✅ | 补测试：scheduler / summarize / HTTP 层 | 已上线：TestClient + 三个层面的测试 | 424 个用例 |
| ✅ | 评估集 | 已上线：`data/eval_set.json` v5（88 题：文章事实 30 / 技术原理 36 / 个人工作文档 8 / 越界负例 14）+ `scripts/eval_retrieval.py` | 分组 hit@k / MRR、top1/topK 负例泄漏率、近 24h 入库覆盖率；支持 `--ids/--limit` 分批与 `--detail` 逐题明细；JSON 不含片段正文 |
| ✅ | Agent 评估集 | 已上线：`data/agent_eval_set.json` + `scripts/eval_agent.py` | 6 题检查答案、工具、耗时；真实评测 6/6 通过 |
| ✅ | schema 版本化 | 已上线：`schema_migrations` + `MIGRATIONS` | `get_schema_version()` |
| ✅ | 分页 + 限流 | 已上线：`/documents?limit=&offset=` + `ratelimit`（429） | — |
| ✅ | 统一异常 + 请求 ID | 已上线：`X-Request-ID` 头 + `{detail, request_id}` 错误体 | — |
| ✅ | 认证 / 多用户 | 已上线：`auth.py` + `users` 表 + `/auth/*` + 登录页；`MKAI_AUTH=1` 开 | 登录鉴权 |
| ✅ | 数据隔离 | 已上线：documents/sessions 加 `user_id`（migration v3），按当前用户过滤；`claim_local_data.py` 归属旧数据 | 多用户各看各的 |
| ✅ | nginx 反代 | 已上线：`docker/nginx.conf` `/api/*`→backend；前端 `shell.js` 自动识别 `/api` 同源基地址 | `:5500` 单入口 |
| ✅ | Redis 队列 | 已上线：`task_queue.py` + `worker.py`；`MKAI_REDIS_URL` 设了 → 收录/抓取进 `mkai:tasks` → worker 做 | 不设=线程（默认） |
| ✅ | Postgres | 已上线：`pg_compat.py` + `pg_schema.py` + `migrate_to_postgres.py`；`MKAI_DB_URL` 设了 → PG（不设=SQLite） | compose 带 postgres:16 |
| ✅ | 编辑笔记 / tags | 已上线：`PATCH /documents/{id}/note` + library 详情「✏️ 编辑笔记」 | 可改 tldr/points/tags |
| ✅ | 语义分块 | 已上线：`split_text_semantic`（句子+embedding 余弦阈值）；`MKAI_SEMANTIC_CHUNK=1` 开 | 默认结构切片（`split_text_structured`：标题/段落优先，超长回退定长 300/50） |
| ✅ | pgvector（PG 向量索引） | 已上线：chunks.embedding_vec vector(1024) + hnsw 余弦索引；_pgvector_search 走 <=> KNN；PG 镜像换 pgvector/pgvector:pg16 | 无扩展自动回退全表余弦 |
| ✅ | 限流外移 Redis | 已上线：MKAI_REDIS_URL 设了 → sorted set 滑窗（多 worker 共享）；Redis 挂了回退内存 | 
atelimit.check 不变 |
| ✅ | Prometheus 指标 | 已上线：GET /metrics（text/plain exposition，进程内计数：请求数/耗时/inflight） | curl /metrics 可见 |
| ✅ | HTTPS（可选配置） | 已上线：docker/nginx.ssl.conf.example + docker/certs/ 步骤文档 | nginx -t 通过 |
| ✅ | 前端 JS 单测 + docker build 进 CI | 已上线：
ode --test tests/frontend/*.mjs（4 个）+ docker build job | GitHub Actions 绿 |

---

## 开发约定

1. **加源不改代码**：源是数据，一律进 `data/sources.json`
2. **加平台只加适配器**：新平台 = 在 `adapters.BACKENDS` 注册一个函数
3. **失败要可见**：适配器拿不到数据要 `raise`，不要静默返回空列表
4. **外部依赖越少越好**：能用标准库就不加包
5. **编码统一 UTF-8**：所有文件无 BOM；HTML 必须写 `<meta charset="UTF-8">`
6. **每次改动更新文档**：`docs/项目框架.md` 的状态列要跟着改

---

## 环境对照

| 项 | 版本 / 值 |
|---|---|
| Python | 3.13 |
| 依赖 | fastapi / uvicorn / python-multipart / requests |
| 对话模型 | qwen3:8b（Ollama） |
| 向量模型 | bge-m3（1024 维） |
| 后端端口 | 8000 |
| 前端端口 | 5500 |

---

## License

[MIT](LICENSE) © 2026 mmmm77b
