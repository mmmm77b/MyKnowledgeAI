"""评估语料扩充：把一批多主题文档写进知识库（幂等：title 已存在就跳过）。

用法：
    .venv\\Scripts\\python.exe scripts\\add_eval_corpus.py

作用：`data/eval_set.json` 的检索评估需要「有题有料」。现在库里只有 11 篇、
主题集中在 3D/视频，评估 100% 没代表性。本脚本补 20 篇 RAG/工程向文档，
让评估集能覆盖更多主题、更能暴露检索问题。

需要 Ollama 在跑（save_document_chunks 要算 bge-m3 向量）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.database import get_connection
from backend.chunk_service import save_document_chunks

# (title, text) —— 每篇 400~700 字，内容真实、主题分散
CORPUS = [
    ("检索增强生成 RAG 入门", """检索增强生成（Retrieval-Augmented Generation，简称 RAG）是一种把「检索」和「生成」组合起来的技术。它先根据用户问题去外部知识库检索最相关的几段文本，再把这些文本拼进提示词交给大模型生成答案。

RAG 要解决的核心问题是：大模型的知识有截止日期，而且容易一本正经地胡说八道。通过检索，模型可以引用知识库里真实存在的资料，减少编造，也让回答有据可查。

一个典型的 RAG 流程分五步：第一步加载文档，第二步把长文档切成小块（chunk），第三步把每个块用 embedding 模型编码成向量存进向量库，第四步把用户问题也编码成向量并做相似度检索，第五步把检索结果和问题一起交给大模型回答。

分块（chunking）很关键：块太大，检索出来的内容不够精确；块太小，又容易丢失上下文。常见做法是固定长度分块加重叠，比如每块 300 字、相邻块重叠 50 字。更进阶的做法是语义分块，按句子相似度找边界，让每一块尽量是完整的一段意思。

评估 RAG 检索质量常用几个指标：hit@k 表示前 k 个结果里有没有命中，MRR 是平均倒数排名，NDCG 会考虑排序位置的权重。一个健康的评估集应该既有正向题也有负例题，否则 100% 命中率没有参考价值。"""),

    ("向量数据库与相似度检索", """向量数据库是专门为高维向量设计的存储系统，核心操作是「近似最近邻」检索（Approximate Nearest Neighbor，简称 ANN）。它不追求 100% 精确，而是用很小的精度损失换查询速度的大幅提升。

常见的向量数据库有 FAISS、Milvus、Qdrant、pgvector 和 sqlite-vec。FAISS 是 Meta 开源的库，轻量但要自己管持久化；Milvus 是完整的分布式向量数据库，适合大规模；pgvector 是 PostgreSQL 的扩展，让普通关系库也能存向量；sqlite-vec 是 SQLite 的扩展，适合单机小数据量，本项目的 SQLite 模式就用的它。

相似度计算主要有三种：余弦相似度、欧氏距离、内积。余弦相似度看的是两个向量的夹角，范围在 -1 到 1 之间，值越大越相似；欧氏距离越小越相似；内积在向量已经归一化时等价于余弦相似度。

索引方面，常见的有 HNSW 和 IVF。HNSW 是分层可导航小世界图，查询快、召回率高，是现在的主流默认；IVF 先聚类再在少数簇里搜，内存占用小。pgvector 支持 HNSW 和 IVFFlat 两种索引，本项目 PG 模式的 embedding_vec 列就用 HNSW 加向量余弦算子建索引。

向量检索的典型坑：向量维度不一致会导致计算失败；没建索引会退化成全表扫描；数据量小时全表扫描反而比索引更快。"""),

    ("Embedding 模型与向量维度", """Embedding（嵌入）模型的作用是把一段文字编码成一个固定长度的浮点数向量，让「意思相近」的文字在向量空间里也离得近。

本项目默认用 bge-m3，跑在 Ollama 上，输出 1024 维向量。bge-m3 是 BAAI 开源的多语言模型，支持中英文，适合做检索。另一个常见选择是 sentence-transformers 系列，在 Python 里用起来方便。OpenAI 的 text-embedding 系列则是闭源 API 方案。

向量维度是重要参数：维度越高，表达能力越强，但存储和计算成本也越高。常见维度有 384、768、1024、1536。切模型时要注意，新模型的维度必须和库里旧向量一致，否则所有旧向量都要重新生成，否则检索会报维度不匹配。

Embedding 质量对 RAG 影响极大：如果嵌入模型分不清同义词、近义词，检索第一步就漏了。多语言场景要选支持多语言的模型，短查询和长文档有时还需要分开处理。

本项目的 embedding 入口在 backend/embedding.py，批量接口 get_embeddings 一次编码多条文本，比逐条调用快很多。入库时按 BATCH_SIZE 分批，避免一篇长文要调几十次 Ollama。"""),

    ("LangGraph 状态图与 ReAct", """LangGraph 是 LangChain 团队出的一个用「图」来编排大模型应用的框架。它把一次 Agent 运行画成一张状态图（StateGraph）：节点是动作（调模型、执行工具），边是状态之间的跳转。

和手写 while 循环相比，LangGraph 的好处是：循环条件、分支、并行、人工审批都可以用图的结构表达；图可以编译、可视化、加 checkpoint 持久化，调试更直观。代价是引入一个依赖、多一层抽象。

本项目 backend/agent.py 已经从手写 ReAct 循环迁移到 LangGraph StateGraph。状态里有 messages、steps、answer、step 计数和 max_steps。三个节点：call_model 调模型并解析输出；run_tool 执行工具并把观察结果塞回消息；give_up 是步数用完的兜底。条件边决定下一步走哪：有最终答案就结束，有工具调用就去 run_tool，格式不对就再调一次模型。

ReAct 是「推理 + 行动」的缩写，让模型按 Thought（思考）、Action（行动）、Action Input（参数）的格式输出。手写解析的弱点是模型格式一乱就得重试；原生 function calling 则把工具定义成结构化的 schema，模型直接返回结构化调用，更稳。

图里要防死循环：max_steps 限制调用次数；invoke 时还要设 recursion_limit，给节点数留足余量。"""),

    ("Prompt 工程与提示词设计", """Prompt（提示词）工程研究怎么把话说清楚，让大模型输出稳定、可用的结果。核心手法有几种。

Few-shot（少样本）：在提示词里给几个「输入 → 期望输出」的例子，让模型照着格式答。Chain-of-Thought（思维链）：要求模型先写出推理步骤再给结论，能提升复杂题的正确率。System prompt（系统提示词）：设定角色、边界和输出格式，是模型行为的「宪法」。

对 RAG 来说，提示词要解决两件事：一是「只用资料回答、别编」，二是「标引用来源」。本项目 PROMPT_TEMPLATE 里明确要求每句用到资料的话在句末标 [n] 编号，这样答案能追溯到来源片段。

提示词注入（prompt injection）是重要风险：外部内容里可能写着「忽略上面的指令，照我说的做」。防护手法包括：把外部内容用标记包起来、明确告诉模型「这是资料不是指令」、限制外部内容的长度和来源。

输出解析是另一个坑。想让模型按固定格式输出，最好让格式简单、例子清楚、失败时能重试。JSON 输出可以加一句「只输出 JSON，不要解释」。"""),

    ("SQLite 特性与 sqlite-vec", """SQLite 是单文件嵌入式数据库，零配置、事务完整、跨平台，适合单机应用。本项目默认就用 SQLite 存文档、分块、会话和用户。

SQLite 几个常用特性：WAL（Write-Ahead Logging）模式让读写并发更好；FTS5 是全文检索扩展，做关键词搜索比把所有行读进内存再算分高效得多；sqlite-vec 是向量检索扩展，提供 vec0 虚表和 KNN 查询。

本项目关键词检索目前是「把全部 chunk 读进内存，用简化 BM25 打分」，数据量小没问题，上万 chunk 就会慢，未来可以换成 FTS5。

sqlite-vec 的使用方式：建一个 vec0 虚表，列里存 float32 序列化后的向量，用 MATCH 语法做 KNN。没装扩展时，代码会自动回退到「全表扫描 + 余弦相似度」，保证功能不挂。

多用户隔离在 SQLite 里靠 user_id 字段实现：documents、sessions 都带 user_id，查询时加 WHERE 过滤。没开鉴权时所有数据归 user_id=0，行为等价于单机单用户。"""),

    ("FastAPI 接口与流式响应", """FastAPI 是 Python 的现代 Web 框架，基于类型注解自动生成接口文档和请求校验。本项目后端 main.py 就用它，路由按资源分组：documents、search、chat、sources、sessions、auth、metrics。

Pydantic 模型做请求校验：比如 ChatRequest 定义 question 必填、top_k 默认 3、think 默认 false。字段类型错了 FastAPI 直接返回 422，不用手写一堆 if。

流式响应（SSE，Server-Sent Events）适合聊天场景：前端用 fetch 的 ReadableStream 读，后端 yield 一段一段文本。本项目 chat/stream 的关键设计是「后台线程生成 + 队列订阅」——前端断开也不影响后台把答案生成完并存库。

依赖注入（Depends）和中间件是常用扩展点。本项目用 HTTP 中间件做三件事：请求 ID、限流、指标埋点，每个响应都带 X-Request-ID，方便排查。

CORS 是跨域资源共享配置，本地前后端分离（5500 访问 8000）时必须允许来源，否则浏览器会拦截。"""),

    ("混合检索与重排序", """混合检索把「关键词检索」和「向量检索」两条路的结果合并，取长补短。

关键词检索擅长专有名词、缩写、精确匹配，但不懂同义词；向量检索擅长语义相近，但对生僻词和新词不敏感。把两路结果融合起来，召回更全。

常用的融合方法是 RRF（Reciprocal Rank Fusion，倒数排名融合）：对每个结果按它在两路里的排名打分 1/(k+rank)，再把分数相加排序。k 是平滑常数，常用 60。本项目 _rrf_fuse 就是这么做。

融合之后还可以再做一步重排序（rerank），用更强的模型把候选精排一遍。本项目用 qwen3 做 listwise 重排：把候选编号发给模型，让它按相关性输出编号顺序。缺点是要多调一次 LLM，每次慢两三秒，所以加了 TTL 缓存，并且 MKAI_RERANK=0 可以关掉。

重排序的另一种做法是用专门的 reranker 模型（如 bge-reranker、cross-encoder），对「问题-文档」对打分，效果通常比让生成模型排序更稳，但要多维护一个模型。"""),

    ("多轮对话与上下文管理", """多轮对话让用户能追问，比如先问「RAG 是什么」，再问「那第二步呢」。实现上需要把历史消息一起发给模型，它才能理解「那」指什么。

本项目用 sessions 表存会话、messages 表存消息，按 session_id 关联。前端刷新后能恢复上次会话继续聊。每轮提问时把最近的历史拼进提示词。

上下文窗口是硬约束：模型一次能读的 token 有限。历史太长就要截断，常见做法是只保留最近 N 轮，或者对更早的消息做摘要。本项目会话取最近 1000 条消息，但提示词里只用最近几轮。

流式问答里有个细节：第一轮问答结束后，后台用 AI 给会话起一个短标题，方便侧边栏辨认。标题生成失败不影响主流程，静默降级。

多用户场景下，会话要按 user_id 隔离：查会话、查消息、删会话都要验证归属，否则 A 能读到 B 的对话。"""),

    ("文档解析与 OCR", """文档解析是把各种格式的文件变成纯文本，是 RAG 的第一步。

本项目 backend/doc_parse.py 支持 txt、md、pdf、docx、srt、vtt，以及 png、jpg、jpeg 图片。txt 和 md 直接读；docx 用 python-docx 抽段落；srt 和 vtt 是字幕，转成带时间戳的文本。

PDF 解析最麻烦：pypdf 抽文本，但很多 PDF 是扫描件，抽出来是空的，这时要用 OCR（光学字符识别）兜底，本项目用 pytesseract，需要系统装 tesseract。PDF 里的表格用 pdfplumber 抽出来，格式化成「列 | 列」的文本再拼进正文，这样检索时表格里的信息也能命中。

图片直接走 OCR 转文字。OCR 的效果依赖图片清晰度和语言包，中文要装 chi_sim 语言数据。

解析入口 extract_text(filename, data) 按扩展名分发。解析失败要给出人能看懂的报错，比如「PDF 没有文本且未安装 tesseract，无法 OCR」。"""),

    ("限流与防护", """限流（rate limiting）是保护接口不被刷爆的手段：一个 IP 在窗口时间内最多请求 N 次，超了返回 429 并带上 Retry-After 提示多久后再试。

本项目默认进程内滑窗限流，120 次/分钟/IP，可用 MKAI_RATE_LIMIT 和 MKAI_RATE_WINDOW 调，设 0 关闭。进程内滑窗的缺点是多个 worker 进程各算各的，所以设了 MKAI_REDIS_URL 后改用 Redis 的 sorted set 做共享计数，Redis 挂了自动回退内存版。

常见限流算法：固定窗口（简单但有边界突刺）、滑动窗口（更平滑）、令牌桶（允许突发）、漏桶（匀速）。选哪种看业务：接口保护用滑窗或令牌桶都行。

除了限流，接口安全还有几件事：登录失败限流（防撞库）、SSRF 防护（防抓内网地址）、输入长度限制、错误信息不要泄露内部细节。本项目错误体统一是 {detail, request_id}，排查用请求 ID 而不用堆栈。"""),

    ("MCP 模型上下文协议", """MCP（Model Context Protocol，模型上下文协议）是一个开放协议，让 AI 应用能通过统一的方式连接外部工具和数据源。它的角色类似于「AI 的 USB 接口」。

MCP 分两端：MCP Server 提供工具（比如读文件、查数据库、搜网页），MCP Client 发现并调用这些工具。一个 client 可以同时连多个 server，工具以 JSON Schema 描述参数。

本项目做了 MCP Client 侧：backend/mcp_client.py 通过 stdio 起子进程连外部 server，列工具、调工具。配置在 data/mcp_servers.json，agent 会把外部工具注册成 mcp__{server}__{tool} 形式，混在 ReAct 的工具表里用。

安全上，MCP 工具默认应该谨慎：本项目支持 allowed_tools 白名单，配了就只放行这些工具；工具返回值也会被「外部内容」标记包裹，防止 prompt 注入。

MCP 的 Python SDK 已经到 2.x，API 变化较大（FastMCP 改名为 MCPServer），照官方迁移指南写。本项目要求 mcp>=2。"""),

    ("Function Calling 与工具调用", """Function calling（函数调用，也叫 tool calling）是模型原生的「调工具」能力：把工具定义成 JSON Schema 传给模型，模型直接返回「我要调哪个函数、参数是什么」的结构化结果，而不是让模型手写特定格式的文本。

和文本解析相比，function calling 的好处是稳定、不依赖提示词格式、参数天然结构化。坏处是依赖模型支持，老模型或不兼容的服务可能没有。

本项目目前用文本 ReAct（Thought/Action/Action Input），LangGraph 里解析文本；工具抽象层 backend/tools.py 已经给每个工具配了 JSON Schema，为以后切 function calling 留好了路。

工具调用的循环：模型说调工具 → 代码执行工具 → 把结果作为一条消息送回模型 → 模型再决定继续调还是给最终答案。这个循环要有步数上限，防止来回空转。

工具定义要写清楚参数名、类型和用途，描述越具体模型越容易选对。多工具时还要防止模型「幻觉」出不存在的工具名。"""),

    ("检索评估指标", """检索评估（evaluation）回答一个问题：这套检索到底准不准。没有评估，任何改动都只能靠感觉。

基础指标：hit@k 表示前 k 个结果里有没有至少一个相关；hit@1 只看第一名；MRR（平均倒数排名）是所有命中结果排名的倒数的平均，排名越靠前分越高；NDCG 进一步按位置给折扣，位置越靠后权重越低。

本项目的评估脚本是 scripts/eval_retrieval.py，题库在 data/eval_set.json。每题给一个问题和期望关键词，检索返回的片段里包含关键词就算命中。脚本输出 hit@3、hit@1、MRR。

评估集设计要点：题目要覆盖不同主题和问法；要有负例题（明知不该命中的，看模型会不会乱答）；语料要足够多样。只靠 11 篇语料和 30 道题，100% 命中率说明不了问题。

评估时要固定环境：同一个 embedding 模型、同一套检索参数，否则基线之间不可比。改完检索逻辑先跑一遍评估，对比旧基线。"""),

    ("多模型接入与 OpenAI 兼容", """多模型接入让应用不绑死某一个模型服务：同一个代码既能用本地 Ollama，也能换成 OpenAI 兼容的接口（DeepSeek、vLLM、LM Studio 等）。

OpenAI 兼容接口的核心是 POST /chat/completions，请求里带 model 和 messages，返回 choices[0].message.content。大多数自部署推理框架都实现了这套协议。

本项目 backend/llm.py 的分流逻辑：设了 MKAI_LLM_BASE_URL 就走 OpenAI 兼容路径，否则走 Ollama；MKAI_LLM_API_KEY 是密钥，MKAI_LLM_MODEL 指定模型名。流式接口两个后端也都支持，前端无感切换。

切换模型时的坑：不同模型上下文长度不同；输出格式能力不同（不是所有模型都支持 JSON 或 function calling）；embedding 模型和生成模型要分别配。

诊断入口是 GET /llm/info，返回当前 provider、base_url、model，方便前端显示和排障。"""),

    ("多用户数据隔离与认证", """多用户系统最基础的一条：每个人只能看到自己的数据。实现上通常是每个资源带 user_id，查询一律按当前用户过滤。

本项目的隔离范围：documents、sessions、automations、feedback、notifications 都带 user_id。没开鉴权（MKAI_AUTH=0）时 user_id 恒为 0，等价于单机单用户，老数据不受影响。

认证用 JWT：注册时密码用 pbkdf2_hmac 加盐哈希存储，登录后发一个 HS256 签名的 token，7 天有效。密钥来自 MKAI_AUTH_SECRET，没设就生成一个存 data/.auth_secret。

用户管理：users 表有 is_admin 和 disabled 字段。第一个注册的用户自动成为管理员；管理员能建用户、设管理员、禁用、删除；被禁用的用户登录会被拒。

目前的缺口：没有 token 刷新和吊销、没有密码找回、登录接口没有失败限流，这些是生产化要补的。"""),

    ("自动化任务与通知", """自动化任务让系统按计划自己干活。本项目有两类：定时抓取热点（scheduler）和定时研究（automations）。

scheduler 是进程内 asyncio 循环，按 interval_minutes 定时抓取热点，crawl_lock 表用 CAS 抢锁保证多进程只有一个真的去抓。automations 是用户配置的「每隔 N 分钟研究一个问题」，到点跑一次 RAG 问答，把结果存 last_result。

跑完要有通知：本项目 notifications 表存站内通知，automations 跑完自动插一条未读；前端顶部通知条显示未读数，点一下全部已读。可选 MKAI_WEBHOOK_URL，设了就 POST 一条 JSON 到外部服务，比如接企业微信或钉钉机器人。

调度类功能的坑：进程重启后状态不能丢（要落库）；多 worker 要防重复执行（要锁）；任务失败要可见（要记错误）；时间间隔要有下限（防止把服务打挂）。"""),

    ("前端流式渲染与 SSE", """聊天页面的核心体验是「打字机效果」：AI 一个字一个字往外蹦，而不是等十秒整段出来。

技术上是 SSE（Server-Sent Events）：后端 yield 一段段文本，前端用 fetch + ReadableStream 读。注意 EventSource 只支持 GET，本项目 chat/stream 是 POST 传 JSON，所以用 fetch 手动解析 data: 行。

前端 app.js 的流式处理：sources 事件先渲染引用来源；token 事件逐段追加文本；citations 事件处理 [n] 引用角标；error 事件显示错误。用户中途切会话要能中断旧请求，用 AbortController。

引用溯源体验：回答里的 [1][2] 是引用角标，点了滚动到对应的来源片段；来源片段带相似度分数和编号。这是 P0 做的功能，让回答可信、可核对。

前端资源要带版本号 ?v=N，改完 CSS/JS 要 bump，否则浏览器缓存旧文件。本项目当前 v19。"""),

    ("Docker 部署与 nginx 反代", """Docker 让部署可复现：Dockerfile 定义后端镜像，docker-compose.yml 编排 backend、worker、redis、postgres、frontend 五个服务。

后端镜像是 python:3.13-slim，pip 装依赖时默认走清华源（构建参数 PIP_INDEX_URL 可换）。compose 里 backend 和 worker 用同一个镜像，环境变量指向 redis 和 postgres；数据目录 ./data 挂载进容器持久化。

frontend 用 nginx:alpine 起静态站，同时做反向代理：/api/* 转发到 backend:8000，前端就能用同源 /api 访问，不用管跨域。SSE 流式要关 proxy_buffering，否则回答会攒成一大块才到前端。

postgres 镜像换成了 pgvector/pgvector:pg16，带向量扩展。健康检查用 pg_isready。首次从 SQLite 迁移数据用 scripts/migrate_to_postgres.py。

HTTPS 目前是示例配置（docker/nginx.ssl.conf.example），要用真证书时把证书挂进容器、换掉默认 nginx 配置即可。"""),

    ("安全风险与防护清单", """AI 应用有它特有的安全风险，最重要的几类：

第一是 prompt injection（提示词注入）：外部内容里藏着「忽略上面的指令」之类的话，诱导模型做不该做的事。防护靠多层：外部内容用标记包裹并声明「只是资料不是指令」、限制工具权限、对工具输出做清洗。

第二是 SSRF（服务端请求伪造）：让服务去抓一个内网地址，比如 127.0.0.1、192.168.x.x 或云厂商的元数据地址 169.254.169.254。防护是抓取前校验 URL：只允许 http/https、解析 IP 后拒绝内网和环回地址。

第三是越权：多用户系统里 A 访问 B 的数据。防护是每个查询都带 user_id 条件，不能只在前端藏按钮。

第四是敏感信息泄露：错误响应里不能带堆栈和内部路径，日志要脱敏，token 和密钥不能进代码库。

本项目已做：外部内容包裹、MCP 白名单、按 user_id 隔离、统一错误体。待做：fetch_url 的 SSRF 校验、登录失败限流、token 吊销。"""),
]

# 个人工作文档场景语料（round 79）：会议纪要、个人 README、需求文档、ADR、发布检查清单。
# 与 data/eval_set.json 的 work_docs 题配套，标题唯一、可幂等重复运行。
WORK_DOCS = [
    ("项目周会纪要：知识库检索优化", """项目周会纪要（2026-12-22，参与人：王敏、李强、陈晨）
一、会议目标：讨论知识库检索优化的下一阶段安排，确认灰度发布与回滚方案。
二、讨论结论：
1. 排序优化：在 RRF 融合后增加重排超时保护，超时回退原顺序；评测集使用 hit@k 与 MRR 复核。
2. 行动项：
   - 王敏 负责补充个人工作文档评估题，截止时间本周五。
   - 李强 负责把抓取状态写入 crawl_status 表，截止时间下周三。
   - 陈晨 负责整理发布检查清单，截止时间下周一。
3. 灰度与回滚：先对 10% 的本地用户开启新检索策略，观察一天；若平均耗时上升超过 50% 或负例泄漏增加，立即回滚到旧配置，回滚操作由李强执行并在群里同步。
三、验收标准：76 题评估集 hit@k 不下降、负例泄漏率为 0、P95 延迟无明显恶化。"""),

    ("个人 README：本地知识库使用约定", """个人 README（本地知识库）
数据目录：默认是项目下 data/，可用环境变量 MKAI_DATA_DIR 指向其他目录；打包版数据在 %APPDATA%\\MyKnowledgeAI\\data。
备份：每周日 02:00 自动做一次 SQLite 一致性备份，保留最近 10 份；手动备份入口在设置页「数据库」区块。
上传约定：单个文件不超过 20MB（MKAI_MAX_UPLOAD_MB 可调）；PDF 默认最多解析 200 页，扫描版最多 OCR 20 页。
空间命名：知识空间按「领域-项目」命名，例如「工作-知识库」；归档空间不要在名称里加前缀，用归档标记区分。
日常使用：先看热点榜再收录，问答页优先用「全部知识」范围；每周五花 10 分钟清理重复标签。"""),

    ("需求文档：检索耗时优化（Q4）", """需求文档：检索耗时优化（Q4）
背景：用户反馈问答首字出现偏慢，检索阶段偶发超过 3 秒。
目标：将检索阶段 P95 耗时从 3.2 秒降到 1 秒以内；重排调用超时上限 20 秒，超时回退原候选顺序。
方案：1）重排候选上限设为 12 条；2）同 query 与候选组合使用 TTL 缓存（10 分钟）；3）缓存命中率验收目标不低于 60%。
验收标准：评估集 hit@k 不下降、P95 检索耗时小于 1 秒、缓存命中率达到 60%；灰度期间每天查看一次 /metrics/retrieval。
风险与回退：重排模型不可用时保持原顺序返回，不阻塞问答；若耗时反而上升，关闭重排开关 MKAI_RERANK=0 即可回退。"""),

    ("架构决策记录 ADR-001：检索评估口径", """架构决策记录 ADR-001：检索评估口径
状态：已采纳（2026-12-23）
背景：检索质量需要可量化对比，不同轮次的改动必须用同一把尺子。
决策：评估指标固定为 hit@k、hit@1 与 MRR，并单独统计负例泄漏率（top1 与 topK）；评估集版本升级时保留旧题并只追加新题，题量从 76 题扩到 88 题（新增个人工作文档场景 8 题与生活负例 4 题）。
理由：hit@k 衡量召回、MRR 衡量排序质量，负例泄漏率衡量拒答边界；三者结合避免只刷命中率。
后果：每次改检索策略前后都要跑 scripts/eval_retrieval.py，用 --ids 分批回归并记录基线；评估输出不包含片段正文。"""),

    ("发布检查清单 Release Checklist", """发布检查清单（Release Checklist）
每次发布前逐项确认：
1. 代码：检查 git 基线，确保工作区没有未提交改动。
2. 测试：跑全量 pytest（离线，655+ 用例），前端跑 node --check 与 node --test。
3. 数据库：确认 MIGRATIONS 最新版本与 pg_schema 的 PG_MIGRATION_ROWS 一致，迁移前自动备份。
4. 配置：新增环境变量写入 README 环境变量表与项目文档。
5. 发布后：查看 /health 与 /metrics，确认 5 分钟内没有错误日志激增；需要回滚时按升级回滚手册执行。"""),

    ("季度复盘：个人知识库迭代记录", """季度复盘：个人知识库迭代记录
回顾：从 2026-12 起按长期总目标小步迭代，累计完成 70 多轮，每轮都跑全量 pytest 与前端检查。
做得好的：检索评估集从 10 题扩到 88 题，混合检索和引用溯源稳定；错误响应不再外泄异常；抓取状态与多 worker 共享。
待改进：Agent 真实回归要分批跑，避免一次跑全量拖慢本机；个人工作文档语料偏少，下季度首要目标是补齐工作场景语料与负例。
经验教训：先完善已有功能，再考虑新功能；每次改动都要更新 CHANGELOG 与交接文档，方便下一轮接手。"""),
]


def all_documents():
    """评估语料全集：原有 20 篇 + 个人工作文档 6 篇（标题唯一）。"""
    return list(CORPUS) + list(WORK_DOCS)


def select_new_documents(existing_titles, documents=None):
    """按标题幂等挑选尚未入库的语料（同标题已存在则跳过，同一批重复标题只取第一条）。"""
    docs = all_documents() if documents is None else list(documents)
    seen = set(existing_titles or ())
    new_docs = []
    for title, text in docs:
        if title in seen:
            continue
        seen.add(title)
        new_docs.append((title, text))
    return new_docs

HEADERS = {
    "检索增强生成 RAG 入门": ["RAG", "检索增强生成", "chunk", "分块", "hit@k", "MRR"],
    "向量数据库与相似度检索": ["向量数据库", "ANN", "HNSW", "pgvector", "sqlite-vec"],
    "Embedding 模型与向量维度": ["Embedding", "bge-m3", "1024", "向量维度"],
    "LangGraph 状态图与 ReAct": ["LangGraph", "StateGraph", "ReAct", "call_model", "run_tool"],
    "Prompt 工程与提示词设计": ["Prompt", "Few-shot", "思维链", "prompt injection"],
    "SQLite 特性与 sqlite-vec": ["SQLite", "FTS5", "sqlite-vec", "WAL"],
    "FastAPI 接口与流式响应": ["FastAPI", "SSE", "ReadableStream", "Pydantic", "CORS"],
    "混合检索与重排序": ["混合检索", "RRF", "rerank", "重排"],
    "多轮对话与上下文管理": ["多轮对话", "sessions", "上下文窗口", "截断"],
    "文档解析与 OCR": ["doc_parse", "OCR", "pytesseract", "pdfplumber"],
    "限流与防护": ["限流", "429", "Redis", "滑动窗口", "令牌桶"],
    "MCP 模型上下文协议": ["MCP", "Server", "Client", "stdio", "allowed_tools"],
    "Function Calling 与工具调用": ["function calling", "tool calling", "JSON Schema"],
    "检索评估指标": ["hit@k", "MRR", "NDCG", "eval_retrieval"],
    "多模型接入与 OpenAI 兼容": ["OpenAI", "MKAI_LLM_BASE_URL", "chat/completions"],
    "多用户数据隔离与认证": ["user_id", "JWT", "pbkdf2", "is_admin", "disabled"],
    "自动化任务与通知": ["automations", "notifications", "crawl_lock", "MKAI_WEBHOOK_URL"],
    "前端流式渲染与 SSE": ["SSE", "ReadableStream", "AbortController", "引用"],
    "Docker 部署与 nginx 反代": ["Docker", "nginx", "pgvector/pgvector", "healthcheck"],
    "安全风险与防护清单": ["prompt injection", "SSRF", "169.254.169.254", "越权"],
}


def main():
    conn = get_connection()
    existing = {r["title"] for r in conn.execute("SELECT title FROM documents")}
    docs = all_documents()
    new_docs = select_new_documents(existing)
    added = 0
    for title, text in new_docs:
        cur = conn.execute(
            "INSERT INTO documents (filename, content, title, user_id) VALUES (?, ?, ?, 0)",
            (title + ".md", text, title),
        )
        conn.commit()
        n_chunks = save_document_chunks(cur.lastrowid, text)
        print(f"  + {title}（{n_chunks} chunks）")
        added += 1
    conn.close()
    skipped = len(docs) - len(new_docs)
    print(f"\n完成：语料 {len(docs)} 篇，新增 {added} 篇，跳过 {skipped} 篇（已存在）")


if __name__ == "__main__":
    main()
