// 抓取设置页：增删改采集源（启用 / 权重 / 关键词 / 后端地址）
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const listEl = document.getElementById("list");
const globalMsg = document.getElementById("globalMsg");

let IMPLS = [];
let HEALTH = {};
let SOURCE_SPACES = [];


// ---------------------------------------------------------------- 工具

function setMsg(node, text, kind) {
    node.textContent = text || "";
    node.className = "msg" + (kind ? " " + kind : "");
}


function parseKeywords(text) {
    return (text || "")
        .split(/[,，\n]+/)
        .map(function (word) { return word.trim(); })
        .filter(function (word) { return word.length > 0; });
}


// 把多个后端的 keywords 合并展示，去重
function collectKeywords(backends) {
    const seen = new Set();
    (backends || []).forEach(function (backend) {
        (backend.keywords || []).forEach(function (word) { seen.add(word); });
    });
    return Array.from(seen);
}


function healthChip(sourceId) {
    const state = HEALTH[sourceId];
    const chip = document.createElement("span");
    chip.className = "health";

    if (!state || state.ok === null || state.ok === undefined) {
        chip.textContent = "未运行";
        return chip;
    }
    if (state.ok) {
        chip.classList.add("ok");
        chip.textContent = "上次成功 · " + (state.backend || "-") +
            (state.latency_ms ? " · " + state.latency_ms + "ms" : "");
    } else {
        chip.classList.add("bad");
        chip.textContent = "上次失败";
        if (state.last_error) chip.title = state.last_error;
    }
    return chip;
}


function fillSpaceOptions(select, selected) {
    if (!select) return;
    select.innerHTML = "";
    const zero = document.createElement("option");
    zero.value = "0";
    zero.textContent = "知识空间：未分组";
    select.appendChild(zero);
    (SOURCE_SPACES || []).filter(function (s) { return !s.archived; }).forEach(function (s) {
        const opt = document.createElement("option");
        opt.value = String(s.id);
        opt.textContent = s.name + " (" + (s.document_count || 0) + ")";
        select.appendChild(opt);
    });
    const want = String(selected == null ? 0 : selected);
    select.value = [...select.options].some(function (o) { return o.value === want; }) ? want : "0";
}


// ---------------------------------------------------------------- 渲染

function buildCard(source, options) {
    const isDraft = Boolean(options && options.draft);
    const card = document.createElement("div");
    card.className = "card" + (isDraft ? " draft" : "");

    card.innerHTML = [
        '<div class="row head">',
        '  <input class="name" type="text" placeholder="源名称">',
        '  <span class="sid"></span>',
        '  <label><input class="enabled" type="checkbox"> 启用</label>',
        '  <label>权重 <input class="weight" type="number" step="0.1" min="0.1" max="10"></label>',
        '  <label title="抓取到新条目后直接建文档进知识库（不经过热点候选池）"><input class="kb-direct" type="checkbox"> 直连知识库</label>',
        '  <select class="kb-space" title="直连知识库的目标空间" style="font-size:12px;padding:3px 6px;border:1px solid #d0d7de;border-radius:6px;"></select>',
        '  <span class="health"></span>',
        '</div>',
        '<label class="lbl">关键词（逗号分隔，留空 = 不过滤）</label>',
        '<textarea class="keywords" rows="2" placeholder="AI, 大模型, Agent, RAG"></textarea>',
        '<details>',
        '  <summary>后端配置（JSON，可改地址 / 加备用后端）</summary>',
        '  <textarea class="backends" rows="10" spellcheck="false"></textarea>',
        '</details>',
        '<div class="actions">',
        '  <button class="save primary">保存</button>',
        '  <button class="del">删除</button>',
        '  <span class="msg"></span>',
        '</div>'
    ].join("\n");

    const nameEl = card.querySelector(".name");
    const sidEl = card.querySelector(".sid");
    const enabledEl = card.querySelector(".enabled");
    const weightEl = card.querySelector(".weight");
    const kbDirectEl = card.querySelector(".kb-direct");
    const kbSpaceEl = card.querySelector(".kb-space");
    const keywordsEl = card.querySelector(".keywords");
    const backendsEl = card.querySelector(".backends");
    const msgEl = card.querySelector(".msg");
    const saveBtn = card.querySelector(".save");
    const delBtn = card.querySelector(".del");

    card.querySelector(".health").replaceWith(healthChip(source.id));
    kbDirectEl.addEventListener("change", function () { kbSpaceEl.disabled = !kbDirectEl.checked; });

    if (isDraft) {
        // 新增：id 可填、类型可选
        const idInput = document.createElement("input");
        idInput.type = "text";
        idInput.className = "srcid";
        idInput.placeholder = "源 id（英文）";
        sidEl.replaceWith(idInput);

        const typeSelect = document.createElement("select");
        typeSelect.className = "impl";
        IMPLS.forEach(function (item) {
            const option = document.createElement("option");
            option.value = item.impl;
            option.textContent = item.label;
            typeSelect.appendChild(option);
        });
        card.querySelector(".row.head").appendChild(typeSelect);

        function applyTemplate() {
            const picked = IMPLS.find(function (item) {
                return item.impl === typeSelect.value;
            });
            backendsEl.value = JSON.stringify([picked.template], null, 2);
        }
        typeSelect.addEventListener("change", applyTemplate);
        applyTemplate();

        nameEl.value = "";
        enabledEl.checked = true;
        weightEl.value = "1";
        keywordsEl.value = "";
        kbDirectEl.checked = false;
        fillSpaceOptions(kbSpaceEl, 0);
        kbSpaceEl.disabled = true;
        delBtn.textContent = "取消";
        delBtn.addEventListener("click", function () { card.remove(); });
        saveBtn.addEventListener("click", function () {
            createSource(idInput, nameEl, enabledEl, weightEl, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl, msgEl, saveBtn);
        });
        return card;
    }

    // 已有源
    nameEl.value = source.name || "";
    sidEl.textContent = source.id;
    enabledEl.checked = source.enabled !== false;
    weightEl.value = String(source.weight == null ? 1 : source.weight);
    const hasDirect = source.kb_space_id !== null && source.kb_space_id !== undefined;
    kbDirectEl.checked = hasDirect;
    fillSpaceOptions(kbSpaceEl, hasDirect ? source.kb_space_id : 0);
    kbSpaceEl.disabled = !hasDirect;
    keywordsEl.value = collectKeywords(source.backends).join(", ");
    backendsEl.value = JSON.stringify(source.backends || [], null, 2);

    saveBtn.addEventListener("click", function () {
        updateSource(source, nameEl, enabledEl, weightEl, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl, msgEl, saveBtn);
    });
    delBtn.addEventListener("click", function () {
        removeSource(source, delBtn, msgEl);
    });

    return card;
}


function renderList(sources) {
    listEl.innerHTML = "";
    sources.forEach(function (source) {
        listEl.appendChild(buildCard(source));
    });
}


// ---------------------------------------------------------------- 组装 payload

function buildPayload(baseId, name, enabled, weight, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl) {
    let backends;
    try {
        backends = JSON.parse(backendsEl.value);
    } catch (error) {
        throw new Error("后端 JSON 格式错误：" + error.message);
    }
    if (!Array.isArray(backends) || backends.length === 0) {
        throw new Error("至少要有一个后端");
    }

    const keywords = parseKeywords(keywordsEl.value);
    backends.forEach(function (backend) {
        if (keywords.length) {
            backend.keywords = keywords.slice();
        } else {
            delete backend.keywords;
        }
    });

    const value = Number(weight.value);
    if (!value || value <= 0 || value > 10) {
        throw new Error("权重必须在 0 到 10 之间");
    }

    return {
        id: baseId,
        name: name.value.trim(),
        enabled: enabled.checked,
        weight: value,
        kb_space_id: (kbDirectEl && kbDirectEl.checked)
            ? Number((kbSpaceEl && kbSpaceEl.value) || 0) : null,
        backends: backends
    };
}


// ---------------------------------------------------------------- 增 / 改 / 删

async function createSource(idInput, name, enabled, weight, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl, msgEl, button) {
    const sourceId = idInput.value.trim();
    if (!/^[a-zA-Z0-9_-]{2,40}$/.test(sourceId)) {
        setMsg(msgEl, "id 只能 2-40 位字母/数字/下划线/短横线", "err");
        return;
    }
    if (!name.value.trim()) {
        setMsg(msgEl, "名称不能为空", "err");
        return;
    }

    let payload;
    try {
        payload = buildPayload(sourceId, name, enabled, weight, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl);
    } catch (error) {
        setMsg(msgEl, error.message, "err");
        return;
    }

    button.disabled = true;
    setMsg(msgEl, "保存中…");
    try {
        const response = await fetch(API + "/sources", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        setMsg(msgEl, "已创建", "ok");
        await loadConfig();
    } catch (error) {
        button.disabled = false;
        setMsg(msgEl, "失败：" + error.message, "err");
    }
}


async function updateSource(source, name, enabled, weight, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl, msgEl, button) {
    if (!name.value.trim()) {
        setMsg(msgEl, "名称不能为空", "err");
        return;
    }

    let payload;
    try {
        payload = buildPayload(source.id, name, enabled, weight, keywordsEl, backendsEl, kbDirectEl, kbSpaceEl);
    } catch (error) {
        setMsg(msgEl, error.message, "err");
        return;
    }
    if (source.note) payload.note = source.note;

    button.disabled = true;
    setMsg(msgEl, "保存中…");
    try {
        const response = await fetch(API + "/sources/" + encodeURIComponent(source.id), {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        setMsg(msgEl, "已保存，下次抓取生效", "ok");
    } catch (error) {
        setMsg(msgEl, "失败：" + error.message, "err");
    } finally {
        button.disabled = false;
    }
}


async function removeSource(source, button, msgEl) {
    if (!confirm("确定删除源「" + source.name + "」？\n只改配置，已抓到的历史条目保留。")) {
        return;
    }
    button.disabled = true;
    try {
        const response = await fetch(API + "/sources/" + encodeURIComponent(source.id), {
            method: "DELETE"
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        await loadConfig();
    } catch (error) {
        button.disabled = false;
        setMsg(msgEl, "删除失败：" + error.message, "err");
    }
}


// ---------------------------------------------------------------- 加载

async function loadImpls() {
    const response = await fetch(API + "/sources/impls");
    const data = await response.json();
    IMPLS = data.impls || [];
}


async function loadSourceSpaces() {
    try {
        const response = await fetch(API + "/spaces");
        if (!response.ok) return;
        const data = await response.json();
        SOURCE_SPACES = data.spaces || [];
    } catch (error) {
        SOURCE_SPACES = [];
    }
}


async function loadConfig() {
    try {
        const response = await fetch(API + "/sources/config");
        if (!response.ok) throw new Error("HTTP " + response.status);
        const config = await response.json();

        try {
            const health = await fetch(API + "/sources/health");
            if (health.ok) {
                const data = await health.json();
                HEALTH = {};
                (data.sources || []).forEach(function (item) {
                    HEALTH[item.id] = item;
                });
            }
        } catch (error) {
            HEALTH = {};
        }

        renderList(config.sources || []);
        globalMsg.textContent = "共 " + (config.sources || []).length + " 个源";
        globalMsg.className = "msg";
    } catch (error) {
        listEl.innerHTML = '<div class="card">加载失败：' + MKAI_HTML.escapeHtml(error.message) +
            "<br>确认后端已启动（uvicorn backend.main:app --reload）</div>";
    }
}


document.getElementById("add").addEventListener("click", function () {
    const card = buildCard({ id: "", name: "", backends: [] }, { draft: true });
    listEl.prepend(card);
    card.querySelector(".name").focus();
});

document.getElementById("reload").addEventListener("click", loadConfig);


// ---------------------------------------------------------------- 定时调度

const schedEnabled = document.getElementById("schedEnabled");
const schedInterval = document.getElementById("schedInterval");
const schedInfo = document.getElementById("schedInfo");
const schedMsg = document.getElementById("schedMsg");
const schedSave = document.getElementById("schedSave");


function formatMoment(iso) {
    if (!iso) return "从未";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "—";
    const pad = function (n) { return String(n).padStart(2, "0"); };
    return pad(date.getHours()) + ":" + pad(date.getMinutes());
}


async function loadScheduler() {
    try {
        const response = await fetch(API + "/scheduler");
        const state = await response.json();

        schedEnabled.checked = Boolean(state.enabled);
        schedInterval.value = state.interval_minutes;

        const parts = [];
        parts.push("上次：" + formatMoment(state.last_run_at));

        if (state.enabled) {
            parts.push("下次：" + formatMoment(state.next_run_at));
            if (state.seconds_until_next !== null && state.seconds_until_next !== undefined) {
                const minutes = Math.round(state.seconds_until_next / 60);
                parts.push(minutes <= 0 ? "即将触发" : "还有 " + minutes + " 分钟");
            }
        } else {
            parts.push("自动抓取已关闭");
        }

        if (state.running) parts.push("正在抓取…");
        if (state.last_error) parts.push("上次错误：" + state.last_error);
        if (state.loop_active === false) parts.push("调度循环未运行");

        schedInfo.textContent = parts.join(" · ");
    } catch (error) {
        schedInfo.textContent = "读取失败：" + error.message;
    }
}


async function saveScheduler() {
    schedSave.disabled = true;
    setMsg(schedMsg, "保存中…");
    try {
        const response = await fetch(API + "/scheduler", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                enabled: schedEnabled.checked,
                interval_minutes: Number(schedInterval.value)
            })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        setMsg(schedMsg, "已保存，最多 20 秒生效", "ok");
        await loadScheduler();
    } catch (error) {
        setMsg(schedMsg, "失败：" + error.message, "err");
    } finally {
        schedSave.disabled = false;
    }
}


schedSave.addEventListener("click", saveScheduler);

// 每 30 秒刷新状态行，能看到倒计时在走
setInterval(loadScheduler, 30000);


loadImpls()
    .then(loadSourceSpaces)
    .then(loadConfig)
    .then(loadScheduler)
    .catch(function (error) {
        listEl.innerHTML = '<div class="card">初始化失败：' + MKAI_HTML.escapeHtml(error.message) + "</div>";
    });
