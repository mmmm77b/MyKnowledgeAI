// 设置页（壳子）：读 GET /settings → 填各 tab。只读展示，之后再做可改。

const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";
const settingsMsg = document.getElementById("settings-msg");

function setSettingsMsg(text, isErr) {
    settingsMsg.textContent = text || "";
    settingsMsg.className = "msg" + (isErr ? " err" : "");
}

async function apiSettings(path) {
    const resp = await fetch(API + path);
    let data = {};
    try { data = await resp.json(); } catch (e) {}
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    return data;
}

function card(title, hint) {
    const c = document.createElement("div");
    c.className = "settings-card";
    const h = document.createElement("h2");
    h.textContent = title;
    c.appendChild(h);
    if (hint) {
        const p = document.createElement("p");
        p.className = "hint";
        p.textContent = hint;
        c.appendChild(p);
    }
    return c;
}

function row(k, v) {
    const r = document.createElement("div");
    r.className = "settings-row";
    const kk = document.createElement("span");
    kk.className = "k";
    kk.textContent = k;
    const vv = document.createElement("span");
    vv.className = "v";
    vv.textContent = v == null ? "—" : String(v);
    r.appendChild(kk);
    r.appendChild(vv);
    return r;
}

function placeholder(text) {
    const p = document.createElement("div");
    p.className = "placeholder";
    p.textContent = text;
    return p;
}

async function renderSettings(s) {
    const model = s.model || {};
    const retrieval = s.retrieval || {};
    const system = s.system || {};
    const account = s.account || {};

    // 模型
    const m = document.getElementById("tab-model");
    m.innerHTML = "";
    const mc = card("模型（LLM）", "当前 provider / model / base_url（来自 GET /llm/info）");
    mc.appendChild(row("provider", model.provider));
    mc.appendChild(row("model", model.model));
    mc.appendChild(row("base_url", model.base_url));
    mc.appendChild(row("图片理解 (vision)", model.vision ? "支持" : "不支持（配视觉模型后自动开）"));
    mc.appendChild(row("工具调用 (function calling)", model.tools ? "支持" : "不支持"));
    m.appendChild(mc);

    // 外部大模型配置（base_url / api_key / model 可改，存 data/llm_config.json）
    const ext = card("外部大模型接口", "填 base_url（OpenAI 兼容 /chat/completions）+ key + 模型名；留空 base_url 就用本地 Ollama");
    function field(label, ph) {
        const lab = document.createElement("div");
        lab.textContent = label;
        lab.style.cssText = "font-size:12px;color:#656d76;margin:8px 0 2px;";
        const inp = document.createElement("input");
        inp.type = label.includes("key") ? "password" : "text";
        inp.placeholder = ph;
        inp.style.cssText = "width:100%;box-sizing:border-box;font-size:13px;padding:7px 10px;" +
            "border:1px solid #d0d7de;border-radius:8px;font-family:inherit;";
        ext.appendChild(lab);
        ext.appendChild(inp);
        return inp;
    }
    const baseInput = field("base_url（例：https://api.deepseek.com/v1）", "https://api.deepseek.com/v1");
    const keyInput = field("api_key", "sk-...");
    const modelInput = field("model（例：deepseek-chat）", "deepseek-chat");

    const btns = document.createElement("div");
    btns.style.cssText = "display:flex;gap:8px;margin-top:10px;";
    const extSaveBtn = document.createElement("button");
    extSaveBtn.className = "btn";
    extSaveBtn.textContent = "保存配置";
    extSaveBtn.style.cssText = "font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
    const testBtn = document.createElement("button");
    testBtn.className = "btn";
    testBtn.textContent = "测试连接";
    testBtn.style.cssText = "font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid #d0d7de;background:#fff;cursor:pointer;";
    const extMsg = document.createElement("div");
    extMsg.className = "msg";
    btns.appendChild(extSaveBtn);
    btns.appendChild(testBtn);
    ext.appendChild(btns);
    ext.appendChild(extMsg);
    m.appendChild(ext);

    try {
        const cfg = await (await fetch(API + "/llm/config")).json();
        baseInput.value = cfg.base_url || "";
        keyInput.value = cfg.api_key || "";
        modelInput.value = cfg.model || "";
    } catch (e) {}

    extSaveBtn.addEventListener("click", async function () {
        extSaveBtn.disabled = true;
        extMsg.textContent = "保存中…";
        try {
            const resp = await fetch(API + "/llm/config", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ base_url: baseInput.value, api_key: keyInput.value,
                                       model: modelInput.value }),
            });
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            const info = await resp.json();
            extMsg.textContent = "已保存，当前 provider: " + info.provider;
        } catch (e) {
            extMsg.textContent = "保存失败：" + e.message;
        }
        extSaveBtn.disabled = false;
    });
    testBtn.addEventListener("click", async function () {
        testBtn.disabled = true;
        extMsg.textContent = "测试中…";
        try {
            const resp = await fetch(API + "/llm/test", { method: "POST" });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
            extMsg.textContent = "连接正常，回复：" + data.reply;
        } catch (e) {
            extMsg.textContent = "连接失败：" + e.message;
        }
        testBtn.disabled = false;
    });

    // 检索
    const r = document.getElementById("tab-retrieval");
    r.innerHTML = "";
    const rc = card("检索", "改完立即生效（存 data/app_settings.json）；相关性门控只保留能回答问题的候选");
    function toggleRow(label, checked, onChange) {
        const box = document.createElement("div");
        box.className = "settings-row";
        const lab = document.createElement("span");
        lab.className = "k";
        lab.textContent = label;
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = !!checked;
        cb.addEventListener("change", function () { onChange(cb.checked); });
        box.appendChild(lab);
        box.appendChild(cb);
        return box;
    }
    const rerankRow = toggleRow("LLM 相关性门控 + 重排 (rerank)", retrieval.rerank, function (v) { retrieval.rerank = v; });
    const semRow = toggleRow("语义分块 (semantic chunk)", retrieval.semantic_chunk, function (v) { retrieval.semantic_chunk = v; });
    rc.appendChild(rerankRow);
    rc.appendChild(semRow);

    const scoreRow = document.createElement("div");
    scoreRow.className = "settings-row";
    const scoreLab = document.createElement("span");
    scoreLab.className = "k";
    scoreLab.textContent = "最低向量相似度阈值（0=不过滤；低于它的片段丢弃，建议 0.3~0.4）";
    const scoreInput = document.createElement("input");
    scoreInput.type = "number";
    scoreInput.min = "0";
    scoreInput.max = "1";
    scoreInput.step = "0.05";
    scoreInput.value = String(retrieval.retrieval_min_score || 0);
    scoreInput.addEventListener("change", function () {
        let v = parseFloat(scoreInput.value);
        if (isNaN(v)) v = 0;
        v = Math.max(0, Math.min(1, v));
        scoreInput.value = String(v);
        retrieval.retrieval_min_score = v;
    });
    scoreRow.appendChild(scoreLab);
    scoreRow.appendChild(scoreInput);
    rc.appendChild(scoreRow);

    const rSave = document.createElement("button");
    rSave.className = "btn";
    rSave.textContent = "保存检索设置";
    rSave.style.cssText = "margin-top:8px;font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
    const rMsg = document.createElement("div");
    rMsg.className = "msg";
    rc.appendChild(rSave);
    rc.appendChild(rMsg);
    r.appendChild(rc);
    rSave.addEventListener("click", async function () {
        try {
            const resp = await fetch(API + "/settings", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ rerank: retrieval.rerank, semantic_chunk: retrieval.semantic_chunk,
                                       retrieval_min_score: retrieval.retrieval_min_score }),
            });
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            rMsg.textContent = "已保存";
        } catch (e) { rMsg.textContent = "保存失败：" + e.message; }
    });

    // 系统
    const sys = document.getElementById("tab-system");
    sys.innerHTML = "";
    const sc = card("系统", "限流参数改完立即生效");
    function numRow(label, value) {
        const box = document.createElement("div");
        box.className = "settings-row";
        const lab = document.createElement("span");
        lab.className = "k";
        lab.textContent = label;
        const inp = document.createElement("input");
        inp.type = "number";
        inp.value = value;
        inp.style.cssText = "width:90px;font-size:13px;padding:4px 8px;border:1px solid #d0d7de;border-radius:6px;";
        box.appendChild(lab);
        box.appendChild(inp);
        return { box, inp };
    }
    const rl = numRow("限流（次/分钟，0=关）", system.rate_limit);
    const rw = numRow("限流窗口（秒）", system.rate_window);
    const apprBox = document.createElement("div");
    apprBox.className = "settings-row";
    const apprLab = document.createElement("span");
    apprLab.textContent = "Agent 需确认的工具（逗号分隔，支持 * 通配）";
    const apprInp = document.createElement("input");
    apprInp.type = "text";
    apprInp.value = system.agent_approval_tools || "";
    apprInp.placeholder = "mcp__*";
    apprInp.style.cssText = "font-size:13px;padding:5px 8px;border:1px solid #d0d7de;" +
        "border-radius:6px;width:220px;";
    apprBox.appendChild(apprLab);
    apprBox.appendChild(apprInp);
    sc.appendChild(rl.box);
    sc.appendChild(rw.box);
    sc.appendChild(apprBox);
    sc.appendChild(row("鉴权（MKAI_AUTH）", system.auth_enabled ? "已开启" : "未开启（单机）"));
    sc.appendChild(row("MCP 外部工具 server", system.mcp_servers != null ? system.mcp_servers : 0));

    // MCP Server 侧（对外暴露知识库给外部 AI 客户端）
    const mcpCard = card("MCP Server（对外提供知识库）",
        "外部 AI 客户端（Claude 桌面版 / IDE）可以通过 MCP 调用你的知识库：工具 search_kb / ask_kb / kb_stats / list_documents / get_document，资源 kb://documents、kb://documents/{id}，提示词 ask_kb / explain_document");
    const code = document.createElement("pre");
    code.style.cssText = "background:#f6f8fa;padding:10px 12px;border-radius:8px;font-size:12px;" +
        "overflow:auto;margin:6px 0;white-space:pre-wrap;word-break:break-all;";
    code.textContent = "命令行：python -m backend.mcp_server\n" +
        "（stdio 传输；加 --http 走 streamable-http，默认 :8765，需设 MKAI_MCP_HTTP_TOKEN 做 Bearer 鉴权）\n\n" +
        "Claude Desktop 的 mcpServers 配置：\n" +
        JSON.stringify({
            mcpServers: {
                myknowledgeai: {
                    command: "D:/kafa/AIProjects/MyKnowledegeAI/.venv/Scripts/python.exe",
                    args: ["-m", "backend.mcp_server"],
                    cwd: "D:/kafa/AIProjects/MyKnowledegeAI",
                },
            },
        }, null, 2);
    mcpCard.appendChild(code);

    // 外部客户端对 MCP Server 的调用日志
    const mcpLogBtn = document.createElement("button");
    mcpLogBtn.className = "btn";
    mcpLogBtn.textContent = "刷新最近调用";
    mcpLogBtn.style.cssText = "font-size:12px;padding:4px 10px;border-radius:6px;" +
        "border:1px solid #d0d7de;background:#fff;cursor:pointer;";
    const mcpLogBox = document.createElement("div");
    mcpLogBox.className = "msg";
    const mcpLogList = document.createElement("div");
    async function loadMcpLogs() {
        try {
            const resp = await fetch(API + "/mcp/logs?limit=10");
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
            mcpLogList.innerHTML = "";
            const logs = data.logs || [];
            if (!logs.length) {
                mcpLogBox.textContent = "外部客户端还没有调用过 MCP Server。";
                return;
            }
            mcpLogBox.textContent = "";
            logs.forEach(function (item) {
                const line = document.createElement("div");
                line.style.cssText = "font-size:12px;padding:3px 0;border-bottom:1px solid #eef1f4;";
                const when = String(item.created_at || "").replace("T", " ").slice(5, 19);
                line.textContent = (item.ok ? "✓ " : "✗ ") + item.kind + " · " + item.name
                    + (item.elapsed_ms != null ? " · " + item.elapsed_ms + " ms" : "")
                    + (when ? " · " + when : "")
                    + (item.ok ? "" : " · " + (item.error || "失败"));
                mcpLogList.appendChild(line);
            });
        } catch (e) {
            mcpLogBox.textContent = "加载调用日志失败：" + e.message;
        }
    }
    mcpLogBtn.addEventListener("click", loadMcpLogs);
    mcpCard.appendChild(mcpLogBtn);
    mcpCard.appendChild(mcpLogBox);
    mcpCard.appendChild(mcpLogList);
    loadMcpLogs();
    sys.appendChild(mcpCard);

    // MCP Client 管理（外部 MCP server → Agent 的工具）
    const clientCard = card("🧩 MCP Client（让 Agent 用外部工具）",
        "配置外部 MCP server（如 filesystem / fetch），Agent 就能调用它们的工具");
    const clientList = document.createElement("div");
    clientList.className = "mcp-client-list";
    const clientMsg = document.createElement("div");
    clientMsg.className = "msg";

    function renderServers(servers) {
        clientList.innerHTML = "";
        if (!servers.length) {
            const empty = document.createElement("div");
            empty.className = "msg";
            empty.textContent = "还没有配置外部 MCP server。下面填一个试试。";
            clientList.appendChild(empty);
            return;
        }
        servers.forEach(function (s) {
            const rowEl = document.createElement("div");
            rowEl.style.cssText = "display:flex;align-items:center;gap:8px;padding:6px 0;" +
                "border-bottom:1px solid #eef1f4;font-size:13px;";
            const nameEl = document.createElement("strong");
            nameEl.textContent = s.name || "(未命名)";
            const cmdEl = document.createElement("span");
            cmdEl.style.cssText = "color:#656d76;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
            cmdEl.textContent = s.command + " " + (s.args || []).join(" ");
            const toggle = document.createElement("button");
            toggle.className = "btn";
            toggle.textContent = s.enabled === false ? "▶ 启用" : "⏸ 停用";
            toggle.style.cssText = "font-size:12px;padding:3px 8px;border-radius:6px;border:1px solid #d0d7de;background:#fff;cursor:pointer;";
            toggle.addEventListener("click", async function () {
                await fetch(API + "/mcp/servers/" + encodeURIComponent(s.name), {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(Object.assign({}, s, { enabled: s.enabled === false })),
                });
                loadServers();
            });
            const del = document.createElement("button");
            del.className = "btn";
            del.textContent = "删除";
            del.title = "删除";
            del.style.cssText = toggle.style.cssText;
            del.addEventListener("click", async function () {
                if (!confirm("删除 MCP server「" + s.name + "」？")) return;
                await fetch(API + "/mcp/servers/" + encodeURIComponent(s.name), { method: "DELETE" });
                loadServers();
            });
            rowEl.appendChild(nameEl);
            rowEl.appendChild(cmdEl);
            rowEl.appendChild(toggle);
            rowEl.appendChild(del);
            clientList.appendChild(rowEl);
        });
    }

    async function loadServers() {
        try {
            const d = await (await fetch(API + "/mcp/servers")).json();
            renderServers(d.servers || []);
        } catch (e) { clientMsg.textContent = "加载失败：" + e.message; }
    }

    const addRow = document.createElement("div");
    addRow.style.cssText = "display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;";
    const nameIn = document.createElement("input");
    nameIn.placeholder = "name（如 filesystem）";
    nameIn.style.cssText = "flex:1;min-width:120px;font-size:12px;padding:5px 8px;border:1px solid #d0d7de;border-radius:6px;";
    const cmdIn = document.createElement("input");
    cmdIn.placeholder = "command（如 npx）";
    cmdIn.style.cssText = nameIn.style.cssText;
    const argsIn = document.createElement("input");
    argsIn.placeholder = "args（空格分隔，如 -y @modelcontextprotocol/server-filesystem .）";
    argsIn.style.cssText = "flex:2;min-width:200px;font-size:12px;padding:5px 8px;border:1px solid #d0d7de;border-radius:6px;";
    const addBtn = document.createElement("button");
    addBtn.className = "btn";
    addBtn.textContent = "添加";
    addBtn.style.cssText = "font-size:12px;padding:5px 12px;border-radius:6px;border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
    addRow.appendChild(nameIn);
    addRow.appendChild(cmdIn);
    addRow.appendChild(argsIn);
    addRow.appendChild(addBtn);
    clientCard.appendChild(clientList);
    clientCard.appendChild(addRow);
    clientCard.appendChild(clientMsg);
    sys.appendChild(clientCard);
    addBtn.addEventListener("click", async function () {
        clientMsg.textContent = "";
        try {
            const resp = await fetch(API + "/mcp/servers", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name: nameIn.value.trim(),
                    command: cmdIn.value.trim(),
                    args: argsIn.value.trim() ? argsIn.value.trim().split(/\s+/) : [],
                    enabled: true,
                }),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
            nameIn.value = ""; cmdIn.value = ""; argsIn.value = "";
            clientMsg.textContent = "已添加，Agent 下次运行会用它";
            renderServers(data.servers || []);
        } catch (e) { clientMsg.textContent = "添加失败：" + e.message; }
    });
    loadServers();

    const sSave = document.createElement("button");
    sSave.className = "btn";
    sSave.textContent = "保存系统设置";
    sSave.style.cssText = "margin-top:8px;font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
    const sMsg = document.createElement("div");
    sMsg.className = "msg";
    sc.appendChild(sSave);
    sc.appendChild(sMsg);
    sys.appendChild(sc);
    sSave.addEventListener("click", async function () {
        try {
            const resp = await fetch(API + "/settings", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ rate_limit: Number(rl.inp.value), rate_window: Number(rw.inp.value), agent_approval_tools: apprInp.value }),
            });
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            sMsg.textContent = "已保存";
        } catch (e) { sMsg.textContent = "保存失败：" + e.message; }
    });

    // 邮件推送（SMTP 可选配置）：只展示脱敏状态 + 管理员测试发送，绝不回显密码
    const email = system.email || {};
    const emailCard = card("邮件推送（SMTP，可选）",
        "所有站内通知（定时研究 / 学习提醒 / Agent 通知）写库后自动推一封邮件；未配置时只留站内通知。" +
        "通过环境变量 MKAI_SMTP_HOST / MKAI_SMTP_PORT / MKAI_SMTP_USER / MKAI_SMTP_PASSWORD / " +
        "MKAI_SMTP_FROM / MKAI_SMTP_TO / MKAI_SMTP_SSL / MKAI_SMTP_TLS / MKAI_SMTP_VERIFY_TLS 配置，改完重启后端生效。");
    emailCard.appendChild(row("状态", email.enabled ? "已启用" : "未配置（仅站内通知）"));
    if (email.enabled) {
        emailCard.appendChild(row("SMTP 服务器", (email.host || "") + ":" + (email.port || "")));
        emailCard.appendChild(row("加密方式", email.ssl ? "SSL" : (email.tls ? "STARTTLS" : "不加密")));
        emailCard.appendChild(row("证书校验",
            email.verify_tls === false ? "已关闭（不校验证书，仅自建/内网）" : "校验服务器证书"));
        emailCard.appendChild(row("登录用户", email.user || "（不认证）"));
        emailCard.appendChild(row("发件人", email.from || "—"));
        emailCard.appendChild(row("收件人", (email.to || []).join(", ") || "—"));
        emailCard.appendChild(row("密码", email.has_password ? "已配置（不回显）" : "未设置"));
    }
    const lastSend = email.last_send || {};
    if (lastSend.last_attempt_at) {
        const sourceLabel = lastSend.last_source === "test" ? "测试发送"
            : (lastSend.last_source === "notify" ? "通知推送" : "发送");
        emailCard.appendChild(row("最近发信", sourceLabel + " · " + lastSend.last_attempt_at));
        emailCard.appendChild(row("上次成功", lastSend.last_success_at || "暂无"));
        if (lastSend.last_error) {
            emailCard.appendChild(row("最近错误", lastSend.last_error));
            if (lastSend.last_error_hint) {
                emailCard.appendChild(row("错误诊断",
                    (lastSend.last_error_code ? "[" + lastSend.last_error_code + "] " : "") +
                    lastSend.last_error_hint));
            }
        }
    }
    const emailMsg = document.createElement("div");
    emailMsg.className = "msg";
    if (email.enabled) {
        const emailBtn = document.createElement("button");
        emailBtn.className = "btn";
        emailBtn.textContent = "发送测试邮件";
        emailBtn.style.cssText = "margin-top:8px;font-size:12px;padding:5px 12px;border-radius:6px;" +
            "border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
        emailBtn.addEventListener("click", async function () {
            emailBtn.disabled = true;
            emailMsg.className = "msg";
            emailMsg.textContent = "发送中…";
            try {
                const resp = await fetch(API + "/settings/email/test", { method: "POST" });
                let data = {};
                try { data = await resp.json(); } catch (e2) {}
                if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
                emailMsg.textContent = "测试邮件已发送（收件人：" + (data.to || []).join(", ") + "）";
            } catch (e) {
                emailMsg.className = "msg err";
                emailMsg.textContent = "发送失败：" + e.message;
            }
            emailBtn.disabled = false;
        });
        emailCard.appendChild(emailBtn);
    }
    emailCard.appendChild(emailMsg);
    sys.appendChild(emailCard);

    // 数据库维护：状态 + 备份 + 恢复 + VACUUM
    const dbCard = card("数据库维护",
        "备份 = 在线一致性快照；恢复会覆盖当前库（恢复前自动先备份一份）；VACUUM 压缩碎片");
    const dbInfo = document.createElement("div");
    dbInfo.className = "msg";
    const dbAuto = document.createElement("div");
    dbAuto.className = "msg";
    const dbList = document.createElement("div");
    const dbMsg = document.createElement("div");
    dbMsg.className = "msg";
    const dbBtns = document.createElement("div");
    dbBtns.style.cssText = "display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;";

    function dbBtn(label, handler, primary) {
        const b = document.createElement("button");
        b.className = "btn";
        b.textContent = label;
        b.style.cssText = "font-size:12px;padding:5px 12px;border-radius:6px;cursor:pointer;" +
            (primary ? "border:1px solid #1f2328;background:#1f2328;color:#fff;"
                     : "border:1px solid #d0d7de;background:#fff;");
        b.addEventListener("click", handler);
        dbBtns.appendChild(b);
        return b;
    }

    async function loadDbStatus() {
        try {
            const s = await (await fetch(API + "/db/status")).json();
            dbInfo.textContent = "schema v" + s.schema_version + " · 文档 " + s.documents +
                " · 片段 " + s.chunks + " · FTS " + s.fts_rows +
                (s.fts_orphans ? "（孤儿 " + s.fts_orphans + "）" : "") +
                " · 缺失向量 " + (s.missing_vectors != null ? s.missing_vectors : 0) +
                " · " + s.journal_mode + " · 外键 " + (s.foreign_keys ? "开" : "关") +
                " · " + (s.size_bytes / 1024 / 1024).toFixed(2) + " MB";
            if (s.embedding && s.embedding.match === false && s.embedding.message) {
                dbInfo.textContent += " · " + s.embedding.message;
            }
            const ab = s.auto_backup || {};
            let autoText = "自动备份：" +
                (ab.enabled ? "已启用（每 " + ab.interval_hours + " 小时）"
                            : "未启用（设置 MKAI_AUTO_BACKUP_HOURS 开启）");
            autoText += " · 上次成功 " + (ab.last_success_at || "暂无");
            if (ab.last_backup) autoText += " · 最近备份 " + ab.last_backup;
            if (ab.last_error) autoText += " · 最近错误 " + ab.last_error;
            dbAuto.textContent = autoText;
        } catch (e) { dbInfo.textContent = "状态读取失败：" + e.message; }
    }

    async function loadDbBackups() {
        try {
            const d = await (await fetch(API + "/db/backups")).json();
            dbList.innerHTML = "";
            (d.backups || []).forEach(function (b) {
                const rowEl = document.createElement("div");
                rowEl.style.cssText = "display:flex;align-items:center;gap:8px;padding:4px 0;" +
                    "border-bottom:1px solid #eef1f4;font-size:12px;";
                const nm = document.createElement("span");
                nm.textContent = b.name;
                nm.style.cssText = "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
                const size = document.createElement("span");
                size.style.color = "#656d76";
                size.textContent = (b.size / 1024 / 1024).toFixed(2) + " MB";
                const rb = document.createElement("button");
                rb.className = "btn";
                rb.textContent = "恢复";
                rb.style.cssText = "font-size:12px;padding:2px 8px;border-radius:6px;" +
                    "border:1px solid #d0d7de;background:#fff;cursor:pointer;";
                rb.addEventListener("click", async function () {
                    if (!confirm("用这份备份覆盖当前数据库？\n" + b.name +
                                 "\n（覆盖前会自动备份当前状态）")) return;
                    dbMsg.textContent = "恢复中…";
                    try {
                        const resp = await fetch(API + "/db/restore", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ name: b.name }),
                        });
                        const data = await resp.json();
                        if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
                        dbMsg.textContent = "已恢复：" + b.name;
                        loadDbStatus();
                        loadDbBackups();
                    } catch (e) { dbMsg.textContent = "恢复失败：" + e.message; }
                });
                rowEl.appendChild(nm);
                rowEl.appendChild(size);
                rowEl.appendChild(rb);
                dbList.appendChild(rowEl);
            });
            if (!(d.backups || []).length) {
                dbList.innerHTML = '<div class="msg">还没有备份。</div>';
            }
        } catch (e) { dbMsg.textContent = "备份列表读取失败：" + e.message; }
    }

    dbBtn("💾 立即备份", async function () {
        dbMsg.textContent = "备份中…";
        try {
            const resp = await fetch(API + "/db/backup", { method: "POST" });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
            dbMsg.textContent = "已备份：" + (data.name || "");
            loadDbStatus();
            loadDbBackups();
        } catch (e) { dbMsg.textContent = "备份失败：" + e.message; }
    }, true);
    dbBtn("🧹 VACUUM 压缩", async function () {
        dbMsg.textContent = "VACUUM 中…";
        try {
            const resp = await fetch(API + "/db/vacuum", { method: "POST" });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
            dbMsg.textContent = "压缩完成：" +
                (data.before / 1024 / 1024).toFixed(2) + " MB → " +
                (data.after / 1024 / 1024).toFixed(2) + " MB";
            loadDbStatus();
        } catch (e) { dbMsg.textContent = "VACUUM 失败：" + e.message; }
    }, false);
    dbBtn("补算缺失向量", async function () {
        dbMsg.textContent = "补算中（会调用 embedding 模型，可能较慢）…";
        try {
            const resp = await fetch(API + "/db/reindex-vectors", { method: "POST" });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
            dbMsg.textContent = "补算完成：成功 " + (data.reindexed || 0) +
                " 条，失败 " + (data.failed || 0) +
                " 条，仍缺 " + (data.remaining || 0) + " 条";
            loadDbStatus();
        } catch (e) { dbMsg.textContent = "补算失败：" + e.message; }
    }, false);

    dbCard.appendChild(dbInfo);
    dbCard.appendChild(dbAuto);
    dbCard.appendChild(dbBtns);
    dbCard.appendChild(dbList);
    dbCard.appendChild(dbMsg);
    sys.appendChild(dbCard);
    loadDbStatus();
    loadDbBackups();

    // 收录质量与抓取健康（GET /metrics/quality，只读统计）
    const qualityCard = card("收录质量与抓取健康",
        "来自 GET /metrics/quality（只读统计，不调模型）：最近一次抓取成功/失败、正文长度分布、重复率与噪音率");
    const qualityInfo = document.createElement("div");
    qualityInfo.className = "msg";
    const qualityBtn = document.createElement("button");
    qualityBtn.className = "btn";
    qualityBtn.textContent = "刷新质量指标";
    qualityBtn.style.cssText = "margin-top:8px;font-size:12px;padding:5px 12px;border-radius:6px;" +
        "border:1px solid #d0d7de;background:#fff;cursor:pointer;";
    qualityBtn.addEventListener("click", loadQuality);
    qualityCard.appendChild(qualityInfo);
    qualityCard.appendChild(qualityBtn);
    sys.appendChild(qualityCard);

    async function loadQuality() {
        try {
            const resp = await fetch(API + "/metrics/quality");
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            const q = await resp.json();
            const crawl = q.crawl || {};
            const dist = q.length_distribution || {};
            const percent = function (value) {
                return (Number(value || 0) * 100).toFixed(1) + "%";
            };
            qualityInfo.textContent =
                "最近抓取：成功 " + (crawl.ok || 0) + " 个源 · 失败 " + (crawl.failed || 0) + " 个源" +
                (crawl.finished_at ? "（" + crawl.finished_at + "）" : "") +
                " · 正文长度分布：<500 " + (dist.lt500 || 0) +
                " / 500-1999 " + (dist["500_2000"] || 0) +
                " / 2000-9999 " + (dist["2000_10000"] || 0) +
                " / ≥10000 " + (dist.gte_10000 || 0) +
                "（平均 " + (q.average_length || 0) + " 字）" +
                " · 重复率 " + percent(q.duplicate_rate) +
                " · 噪音率 " + percent(q.noise_rate);
        } catch (e) {
            qualityInfo.textContent = "质量指标读取失败：" + e.message;
        }
    }
    loadQuality();

    // 账户
    const a = document.getElementById("tab-account");
    a.innerHTML = "";
    const ac = card("账户", "");
    ac.appendChild(row("用户 id", account.id));
    ac.appendChild(row("用户名", account.username || "（未登录 / 单机）"));
    a.appendChild(ac);

    // 主线（内容理解 Agent 用）
    const mlc = card("🎯 当前主线", "内容入库时按这条主线判断：匹配→优先收 / 不匹配→待分类 / 垃圾→跳过");
    const ta = document.createElement("textarea");
    ta.id = "mainline-input";
    ta.rows = 4;
    ta.style.cssText = "width:100%;box-sizing:border-box;font-size:13px;padding:8px 10px;" +
        "border:1px solid #d0d7de;border-radius:8px;font-family:inherit;resize:vertical;";
    const saveBtn = document.createElement("button");
    saveBtn.className = "btn";
    saveBtn.textContent = "保存主线";
    saveBtn.style.cssText = "margin-top:8px;font-size:13px;padding:6px 14px;border-radius:8px;" +
        "border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
    const mMsg = document.createElement("div");
    mMsg.className = "msg";
    mlc.appendChild(ta);
    mlc.appendChild(saveBtn);
    mlc.appendChild(mMsg);
    a.appendChild(mlc);

    // 加载主线
    try {
        const ml = await (await fetch(API + "/profile/mainline")).json();
        ta.value = ml.mainline || "";
    } catch (e) {}
    saveBtn.addEventListener("click", async function () {
        saveBtn.disabled = true;
        mMsg.textContent = "保存中…";
        try {
            const resp = await fetch(API + "/profile/mainline", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ mainline: ta.value }),
            });
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            mMsg.textContent = "已保存主线";
        } catch (e) {
            mMsg.textContent = "保存失败：" + e.message;
        }
        saveBtn.disabled = false;
    });

    // 长期记忆（Agent 与学习讲解会参考）
    const memc = card("🧠 长期记忆", "保存你的偏好、背景或学习目标；Agent 与学习讲解会自动参考，可随时删除");
    const memList = document.createElement("div");
    const memMsg = document.createElement("div");
    memMsg.className = "msg";
    const memAddRow = document.createElement("div");
    memAddRow.style.cssText = "display:flex;gap:6px;margin-top:8px;";
    const memInput = document.createElement("input");
    memInput.type = "text";
    memInput.placeholder = "例如：我是 Java 转 Python，喜欢先看原理再看代码";
    memInput.style.cssText = "flex:1;min-width:120px;font-size:13px;padding:7px 10px;" +
        "border:1px solid #d0d7de;border-radius:8px;font-family:inherit;";
    const memBtn = document.createElement("button");
    memBtn.className = "btn";
    memBtn.textContent = "添加记忆";
    memBtn.style.cssText = "font-size:13px;padding:6px 14px;border-radius:8px;" +
        "border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
    memAddRow.appendChild(memInput);
    memAddRow.appendChild(memBtn);
    memc.appendChild(memList);
    memc.appendChild(memAddRow);
    memc.appendChild(memMsg);
    a.appendChild(memc);

    async function loadMemories() {
        try {
            const resp = await fetch(API + "/memories");
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
            memList.innerHTML = "";
            const items = data.memories || [];
            if (!items.length) {
                const empty = document.createElement("div");
                empty.className = "msg";
                empty.textContent = "还没有长期记忆。";
                memList.appendChild(empty);
                return;
            }
            items.forEach(function (item) {
                const rowEl = document.createElement("div");
                rowEl.style.cssText = "display:flex;align-items:center;gap:8px;padding:5px 0;" +
                    "border-bottom:1px solid #eef1f4;font-size:13px;";
                const text = document.createElement("span");
                text.style.cssText = "flex:1;white-space:pre-wrap;word-break:break-word;";
                text.textContent = item.content;
                const del = document.createElement("button");
                del.className = "btn";
                del.textContent = "删除";
                del.style.cssText = "font-size:12px;padding:2px 8px;border-radius:6px;" +
                    "border:1px solid #d0d7de;background:#fff;cursor:pointer;";
                del.addEventListener("click", async function () {
                    const r = await fetch(API + "/memories/" + item.id, { method: "DELETE" });
                    if (r.ok) { loadMemories(); } else { memMsg.textContent = "删除失败"; }
                });
                rowEl.appendChild(text);
                rowEl.appendChild(del);
                memList.appendChild(rowEl);
            });
        } catch (e) { memMsg.textContent = "加载长期记忆失败：" + e.message; }
    }
    memBtn.addEventListener("click", async function () {
        const content = memInput.value.trim();
        if (!content) { memMsg.textContent = "请输入要记住的内容"; return; }
        memBtn.disabled = true;
        try {
            const resp = await fetch(API + "/memories", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ content: content }),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
            memInput.value = "";
            memMsg.textContent = "已添加，下次 Agent 运行 / 学习讲解会参考";
            loadMemories();
        } catch (e) { memMsg.textContent = "添加失败：" + e.message; }
        memBtn.disabled = false;
    });
    loadMemories();

    // 改密码（鉴权开启时可用）
    const pc = card("修改密码", "需要先开启鉴权（MKAI_AUTH=1）并登录；新密码至少 8 位，改完需重新登录");
    const oldP = document.createElement("input");
    oldP.type = "password";
    oldP.placeholder = "旧密码";
    oldP.autocomplete = "current-password";
    oldP.style.cssText = "width:100%;box-sizing:border-box;font-size:13px;padding:7px 10px;" +
        "border:1px solid #d0d7de;border-radius:8px;font-family:inherit;margin-bottom:6px;";
    const newP = document.createElement("input");
    newP.type = "password";
    newP.placeholder = "新密码（至少 8 位）";
    newP.autocomplete = "new-password";
    newP.style.cssText = oldP.style.cssText;
    const newP2 = document.createElement("input");
    newP2.type = "password";
    newP2.placeholder = "确认新密码";
    newP2.autocomplete = "new-password";
    newP2.style.cssText = oldP.style.cssText;
    const pBtn = document.createElement("button");
    pBtn.className = "btn";
    pBtn.textContent = "修改密码";
    pBtn.style.cssText = "font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;margin-top:6px;";
    const pMsg = document.createElement("div");
    pMsg.className = "msg";
    pc.appendChild(oldP);
    pc.appendChild(newP);
    pc.appendChild(newP2);
    pc.appendChild(pBtn);
    pc.appendChild(pMsg);
    a.appendChild(pc);
    function setPwdMsg(text, isErr) {
        pMsg.style.color = isErr ? "#b91c1c" : "#15803d";
        pMsg.textContent = text || "";
    }
    pBtn.addEventListener("click", async function () {
        if (!oldP.value) { setPwdMsg("请输入旧密码", true); return; }
        if (newP.value.length < 8) { setPwdMsg("新密码至少 8 位", true); return; }
        if (newP.value !== newP2.value) { setPwdMsg("两次输入的新密码不一致", true); return; }
        pBtn.disabled = true;
        setPwdMsg("提交中…", false);
        try {
            const resp = await fetch(API + "/auth/password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ old_password: oldP.value, new_password: newP.value }),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || "HTTP " + resp.status);
            setPwdMsg("密码已修改，请重新登录…", false);
            oldP.value = "";
            newP.value = "";
            newP2.value = "";
            pBtn.disabled = true;
            setTimeout(function () { window.location.href = "login.html"; }, 800);
        } catch (e) {
            setPwdMsg("修改密码失败：" + e.message, true);
            pBtn.disabled = false;
        }
    });

    // 关于
    const ab = document.getElementById("tab-about");
    ab.innerHTML = "";
    const abc = card("关于 MyKnowledgeAI", "本地优先的 AI 技术热点采集 + 个人知识库");
    abc.appendChild(row("版本", "v0.1.0"));
    abc.appendChild(row("后端", "FastAPI + SQLite（可选 Postgres） + Ollama"));
    abc.appendChild(row("仓库", "github.com/mmmm77b/MyKnowledgeAI"));
    ab.appendChild(abc);

    const infoCard = card("系统信息", "来自 GET /system/info（版本 / schema / 待跑迁移 / 运行环境）");
    const infoBody = document.createElement("div");
    const infoMsg = document.createElement("div");
    infoMsg.className = "msg";

    function formatUptime(seconds) {
        const total = Math.max(0, Math.floor(Number(seconds) || 0));
        const d = Math.floor(total / 86400);
        const h = Math.floor((total % 86400) / 3600);
        const m = Math.floor((total % 3600) / 60);
        const s = total % 60;
        const parts = [];
        if (d) parts.push(d + " 天");
        if (h) parts.push(h + " 小时");
        if (m) parts.push(m + " 分钟");
        if (s || !parts.length) parts.push(s + " 秒");
        return parts.join(" ");
    }

    async function loadSystemInfo() {
        infoMsg.className = "msg";
        infoMsg.textContent = "读取系统信息…";
        try {
            const resp = await fetch(API + "/system/info");
            let info = {};
            try { info = await resp.json(); } catch (e) {}
            if (!resp.ok) throw new Error(info.detail || ("HTTP " + resp.status));
            const pending = info.pending_migrations || [];
            const schemaVersion = info.schema_version != null ? info.schema_version : "?";
            const schemaLatest = info.schema_latest != null ? info.schema_latest : "?";
            infoBody.innerHTML = "";
            infoBody.appendChild(row("应用版本", "v" + (info.app_version || "-")));
            infoBody.appendChild(row("Schema", "v" + schemaVersion + "（最新 v" + schemaLatest + "）"));
            infoBody.appendChild(row("待跑迁移", pending.length ? pending.join("、") : "无"));
            infoBody.appendChild(row("Python", info.python || "-"));
            infoBody.appendChild(row("平台", info.platform || "-"));
            infoBody.appendChild(row("运行时长", formatUptime(info.uptime_seconds)));
            infoBody.appendChild(row("数据目录", info.data_dir || "-"));
            infoMsg.textContent = "已刷新：" + new Date().toLocaleTimeString();
        } catch (e) {
            infoMsg.textContent = "系统信息读取失败：" + e.message;
        }
    }

    const infoBtn = document.createElement("button");
    infoBtn.className = "btn";
    infoBtn.textContent = "刷新系统信息";
    infoBtn.style.cssText = "font-size:12px;padding:4px 10px;border-radius:6px;" +
        "border:1px solid #d0d7de;background:#fff;cursor:pointer;margin-top:8px;";
    infoBtn.addEventListener("click", loadSystemInfo);
    infoCard.appendChild(infoBody);
    infoCard.appendChild(infoBtn);
    infoCard.appendChild(infoMsg);
    ab.appendChild(infoCard);
    loadSystemInfo();
}

function initTabs() {
    const nav = document.getElementById("settings-nav");
    nav.addEventListener("click", function (e) {
        const btn = e.target.closest("button[data-tab]");
        if (!btn) return;
        document.querySelectorAll("#settings-nav button").forEach(function (b) {
            b.classList.toggle("active", b === btn);
        });
        document.querySelectorAll(".settings-tab").forEach(function (s) {
            s.style.display = (s.id === "tab-" + btn.dataset.tab) ? "" : "none";
        });
    });
}

async function loadSettings() {
    setSettingsMsg("加载中…");
    try {
        const s = await apiSettings("/settings");
        await renderSettings(s);
        setSettingsMsg("");
    } catch (e) {
        setSettingsMsg("加载失败：" + e.message, true);
    }
}

initTabs();
loadSettings();
