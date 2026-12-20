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
    mc.appendChild(row("图片理解 (vision)", model.vision ? "✅ 支持" : "❌ 不支持（配视觉模型后自动开）"));
    mc.appendChild(row("工具调用 (function calling)", model.tools ? "✅ 支持" : "❌ 不支持"));
    m.appendChild(mc);

    // 外部大模型配置（base_url / api_key / model 可改，存 data/llm_config.json）
    const ext = card("🔌 外部大模型接口", "填 base_url（OpenAI 兼容 /chat/completions）+ key + 模型名；留空 base_url 就用本地 Ollama");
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
    saveBtn.style.cssText = "font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";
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
            extMsg.textContent = "✅ 已保存，当前 provider: " + info.provider;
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
            extMsg.textContent = "✅ 连接正常，回复：" + data.reply;
        } catch (e) {
            extMsg.textContent = "连接失败：" + e.message;
        }
        testBtn.disabled = false;
    });

    // 检索
    const r = document.getElementById("tab-retrieval");
    r.innerHTML = "";
    const rc = card("检索", "");
    rc.appendChild(row("LLM 重排 (rerank)", retrieval.rerank ? "开" : "关"));
    rc.appendChild(row("语义分块 (semantic chunk)", retrieval.semantic_chunk ? "开" : "关"));
    r.appendChild(rc);
    r.appendChild(placeholder("🔜 以后这里可以：调 top_k、rerank 开关、阈值"));

    // 系统
    const sys = document.getElementById("tab-system");
    sys.innerHTML = "";
    const sc = card("系统", "");
    sc.appendChild(row("限流（次/分钟）", system.rate_limit));
    sc.appendChild(row("限流窗口（秒）", system.rate_window));
    sc.appendChild(row("鉴权（MKAI_AUTH）", system.auth_enabled ? "已开启" : "未开启（单机）"));
    sc.appendChild(row("日志级别", system.log_level));
    sc.appendChild(row("MCP 外部工具 server", system.mcp_servers != null ? system.mcp_servers : 0));
    sys.appendChild(sc);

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
    extSaveBtn.addEventListener("click", async function () {
        extSaveBtn.disabled = true;
        mMsg.textContent = "保存中…";
        try {
            const resp = await fetch(API + "/profile/mainline", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ mainline: ta.value }),
            });
            if (!resp.ok) throw new Error("HTTP " + resp.status);
            mMsg.textContent = "✅ 已保存主线";
        } catch (e) {
            mMsg.textContent = "保存失败：" + e.message;
        }
        saveBtn.disabled = false;
    });

    // 关于
    const ab = document.getElementById("tab-about");
    ab.innerHTML = "";
    const abc = card("关于 MyKnowledgeAI", "本地优先的 AI 技术热点采集 + 个人知识库");
    abc.appendChild(row("版本", "v0.1.0"));
    abc.appendChild(row("后端", "FastAPI + SQLite（可选 Postgres） + Ollama"));
    abc.appendChild(row("仓库", "github.com/mmmm77b/MyKnowledgeAI"));
    ab.appendChild(abc);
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
