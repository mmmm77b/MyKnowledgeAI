// AI 技术热点页：列表 / 抓取 / 收录
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const listEl = document.getElementById("list");
const statusEl = document.getElementById("status");
const windowEl = document.getElementById("window");
const refreshBtn = document.getElementById("refresh");
const reloadBtn = document.getElementById("reload");
const batchBtn = document.getElementById("batch-ingest");
const selectAllBtn = document.getElementById("select-unindexed");

let pollTimer = null;
let batchRunning = false;
let coverageLabel = "";
const selectedItems = new Map();


function updateBatchButton() {
    if (batchRunning) {
        batchBtn.textContent = "批量收录中…";
        batchBtn.disabled = true;
        selectAllBtn.disabled = true;
        return;
    }
    batchBtn.textContent = "收录选中 " + selectedItems.size + " 条";
    batchBtn.disabled = refreshBtn.disabled || selectedItems.size === 0;
    const selectable = Array.from(listEl.querySelectorAll(".batch-select input"))
        .filter(function (checkbox) { return !checkbox.disabled; });
    const allSelected = selectable.length > 0 && selectable.every(function (checkbox) {
        return checkbox.checked;
    });
    selectAllBtn.textContent = allSelected ? "取消全选" : "全选可见未收录";
    selectAllBtn.disabled = refreshBtn.disabled || selectable.length === 0;
}


function toggleVisibleSelection() {
    if (batchRunning || refreshBtn.disabled) return;
    const selectable = Array.from(listEl.querySelectorAll(".batch-select input"))
        .filter(function (checkbox) { return !checkbox.disabled; });
    if (!selectable.length) return;
    const selectAll = !selectable.every(function (checkbox) { return checkbox.checked; });
    selectable.forEach(function (checkbox) {
        checkbox.checked = selectAll;
        checkbox.dispatchEvent(new Event("change", { bubbles: true }));
    });
}


// 把一条热点渲染成卡片
function renderCard(hotspot, index) {
    const card = document.createElement("div");
    card.className = "card";

    const top = document.createElement("div");
    top.className = "card-top";

    const rank = document.createElement("div");
    rank.className = "rank";
    rank.textContent = index + 1;

    const body = document.createElement("div");
    body.style.flex = "1";
    body.style.minWidth = "0";

    const title = document.createElement("h2");
    const safeUrl = MKAI_HTML.safeHttpUrl(hotspot.url);
    if (safeUrl) {
        const link = document.createElement("a");
        link.href = safeUrl;
        link.target = "_blank";
        link.rel = "noreferrer";
        link.textContent = hotspot.title;
        title.appendChild(link);
    } else {
        title.textContent = hotspot.title;
    }

    const meta = document.createElement("div");
    meta.className = "meta";

    const score = document.createElement("span");
    score.className = "score";
    score.textContent = "热度 " + hotspot.score.toFixed(2);
    meta.appendChild(score);

    // 同一事件被几个源报道
    if (hotspot.count > 1) {
        const corr = document.createElement("span");
        corr.className = "chip corro";
        corr.textContent = hotspot.count + " 个源同时报道";
        meta.appendChild(corr);
    }

    hotspot.sources.forEach(function (sourceId) {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = sourceId;
        meta.appendChild(chip);
    });

    const when = document.createElement("span");
    when.className = "chip";
    when.textContent = formatTime(hotspot.published_at);
    meta.appendChild(when);

    // 每个条目一个"收录"按钮（收录第一条就行）
    const item = hotspot.items[0];
    if (item.document_id) {
        const done = document.createElement("span");
        done.className = "chip";
        done.style.background = "#dcfce7";
        done.style.color = "#166534";
        done.textContent = "已收录";
        meta.appendChild(done);
    } else {
        const btn = document.createElement("button");
        btn.textContent = "收录到知识库";
        btn.className = "hotspot-ingest";
        btn.style.cssText =
            "margin-left:auto;font-size:12px;padding:5px 12px;border-radius:6px;" +
            "border:1px solid #1f2328;background:#fff;color:#1f2328;cursor:pointer";
        btn.addEventListener("click", function () {
            ingest(item.id, btn, body);
        });

        const selectLabel = document.createElement("label");
        selectLabel.className = "batch-select";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.setAttribute("aria-label", "选择批量收录：" + hotspot.title);
        checkbox.addEventListener("change", function () {
            if (checkbox.checked) {
                selectedItems.set(item.id, {
                    itemId: item.id,
                    button: btn,
                    container: body,
                    checkbox: checkbox,
                });
            } else {
                selectedItems.delete(item.id);
            }
            updateBatchButton();
        });
        selectLabel.appendChild(checkbox);
        const selectText = document.createElement("span");
        selectText.textContent = "批量";
        selectLabel.appendChild(selectText);
        meta.appendChild(selectLabel);
        meta.appendChild(btn);
    }

    body.appendChild(title);
    body.appendChild(meta);
    top.appendChild(rank);
    top.appendChild(body);
    card.appendChild(top);
    return card;
}


// 收录完成后把笔记卡片插到列表下面
function renderNote(container, note, extractBackend) {
    const box = document.createElement("div");
    box.className = "note";

    if (!note) {
        box.textContent = "已收录，但笔记生成失败（检查 Ollama 是否在运行）。";
        container.appendChild(box);
        return;
    }

    if (note.tldr) {
        const tldr = document.createElement("h3");
        tldr.textContent = note.tldr;
        box.appendChild(tldr);
    }
    if (note.problem) {
        const p = document.createElement("p");
        p.textContent = "解决的问题：" + note.problem;
        box.appendChild(p);
    }
    if (Array.isArray(note.points) && note.points.length) {
        const ul = document.createElement("ul");
        note.points.forEach(function (point) {
            const li = document.createElement("li");
            li.textContent = point;
            ul.appendChild(li);
        });
        box.appendChild(ul);
    }
    if (note.lecture) {
        const lecture = document.createElement("div");
        lecture.style.whiteSpace = "pre-wrap";
        lecture.textContent = note.lecture;
        box.appendChild(lecture);
    }

    const backendNames = { local: "自动抓取", jina: "Jina 渲染", manual: "手动粘贴" };
    if (extractBackend && backendNames[extractBackend]) {
        const source = document.createElement("div");
        source.style.cssText = "margin-top:10px;font-size:11px;color:#94a3b8;";
        source.textContent = "正文来源：" + backendNames[extractBackend];
        box.appendChild(source);
    }

    container.appendChild(box);
}


function formatTime(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const minutes = Math.floor((Date.now() - date.getTime()) / 60000);
    if (minutes < 60) return minutes + " 分钟前";
    if (minutes < 1440) return Math.floor(minutes / 60) + " 小时前";
    return Math.floor(minutes / 1440) + " 天前";
}


function formatCoverage(coverage) {
    if (!coverage) return "";
    const recent = Number(coverage.recent_items || 0);
    const indexed = Number(coverage.indexed_items || 0);
    const rate = Number(coverage.index_rate || 0);
    return "入库覆盖 " + indexed + "/" + recent + "（" + (rate * 100).toFixed(1) + "%）";
}


async function refreshCoverage() {
    const response = await fetch(
        API + "/hotspots?hours=" + windowEl.value + "&limit=1"
    );
    if (!response.ok) throw new Error("HTTP " + response.status);
    const data = await response.json();
    coverageLabel = formatCoverage(data.coverage);
}


// ---------------------------------------------------------------- 今日简报
const briefingBtn = document.getElementById("briefing-btn");
const briefingBox = document.getElementById("briefing-box");


function renderBriefing(data) {
    briefingBox.innerHTML = "";
    briefingBox.style.display = "";

    const box = document.createElement("div");
    box.className = "briefing";

    const title = document.createElement("h2");
    title.textContent = data.headline || "AI 行业简报";
    box.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "brief-meta";
    meta.textContent = data.date + " · 过去 " + data.hours + " 小时 · 资讯 " +
        data.item_count + " 条 · 热点 " + data.cluster_count + " 个" +
        (data.llm ? " · LLM 摘要" : " · 规则摘要");
    box.appendChild(meta);

    if (data.overview) {
        const overview = document.createElement("p");
        overview.textContent = data.overview;
        box.appendChild(overview);
    }
    if ((data.key_points || []).length) {
        const ul = document.createElement("ul");
        data.key_points.forEach(function (point) {
            const li = document.createElement("li");
            li.textContent = point;
            ul.appendChild(li);
        });
        box.appendChild(ul);
    }

    const actions = document.createElement("div");
    actions.className = "brief-actions";
    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "primary";
    saveBtn.textContent = "保存到知识库";
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.textContent = "收起";
    const msg = document.createElement("span");
    msg.className = "status";
    actions.appendChild(saveBtn);
    actions.appendChild(closeBtn);
    actions.appendChild(msg);
    box.appendChild(actions);
    briefingBox.appendChild(box);

    closeBtn.addEventListener("click", function () {
        briefingBox.style.display = "none";
    });
    saveBtn.addEventListener("click", async function () {
        saveBtn.disabled = true;
        msg.textContent = "保存中（会重新生成并切片向量）…";
        try {
            const resp = await fetch(API + "/briefing/save", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ hours: data.hours || 24, limit: 15, use_llm: true }),
            });
            const res = await resp.json();
            if (!resp.ok) throw new Error(res.detail || ("HTTP " + resp.status));
            msg.textContent = res.duplicate
                ? "知识库已有同名简报，已跳过"
                : "已保存到知识库（" + res.total_chunks + " 个片段）";
        } catch (error) {
            msg.textContent = "保存失败：" + error.message;
        }
        saveBtn.disabled = false;
    });
}


async function generateBriefing() {
    briefingBtn.disabled = true;
    briefingBtn.textContent = "生成中…";
    statusEl.textContent = "正在聚合热点并生成简报…";
    try {
        const resp = await fetch(API + "/briefing/daily?hours=" + windowEl.value + "&limit=15");
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        renderBriefing(data);
        statusEl.textContent = "简报已生成";
    } catch (error) {
        statusEl.textContent = "生成简报失败：" + error.message;
    }
    briefingBtn.disabled = false;
    briefingBtn.textContent = "生成今日简报";
}


briefingBtn.addEventListener("click", generateBriefing);
windowEl.addEventListener("change", function () {
    briefingBox.style.display = "none";
});


async function load() {
    if (!batchRunning) {
        selectedItems.clear();
        updateBatchButton();
    }
    listEl.innerHTML = "";
    const hours = windowEl.value;
    statusEl.textContent = "加载中…";
    try {
        const response = await fetch(API + "/hotspots?hours=" + hours + "&limit=30");
        if (!response.ok) throw new Error("HTTP " + response.status);
        const data = await response.json();
        coverageLabel = formatCoverage(data.coverage);
        const coverageSuffix = coverageLabel ? " · " + coverageLabel : "";

        if (!data.hotspots.length) {
            listEl.innerHTML =
                '<div class="empty">还没有数据。点"立即抓取"，等几秒再刷新。</div>';
            statusEl.textContent = "共 0 条" + coverageSuffix;
            updateBatchButton();
            return;
        }

        data.hotspots.forEach(function (hotspot, index) {
            listEl.appendChild(renderCard(hotspot, index));
        });
        statusEl.textContent =
            data.hotspots.length + " 条热点 / 原始 " + data.total_items + " 条" + coverageSuffix;
        updateBatchButton();
    } catch (error) {
        coverageLabel = "";
        listEl.innerHTML =
            '<div class="empty">加载失败：' + MKAI_HTML.escapeHtml(error.message) +
            '<br>确认后端已启动（uvicorn backend.main:app --reload）</div>';
        statusEl.textContent = "";
        updateBatchButton();
    }
}


async function refresh() {
    refreshBtn.disabled = true;
    updateBatchButton();
    statusEl.textContent = "正在抓取…";
    try {
        await fetch(API + "/hotspots/refresh", { method: "POST" });
        poll();
    } catch (error) {
        statusEl.textContent = "抓取请求失败：" + error.message;
        refreshBtn.disabled = false;
        updateBatchButton();
    }
}


function poll() {
    clearTimeout(pollTimer);
    fetch(API + "/hotspots/refresh/status")
        .then(function (response) { return response.json(); })
        .then(function (state) {
            if (state.running) {
                statusEl.textContent = "正在抓取…";
                pollTimer = setTimeout(poll, 2000);
                return;
            }
            const parts = state.sources.map(function (source) {
                return source.id + (source.ok ? "✓" : "✗");
            });
            statusEl.textContent = "抓取完成：" + parts.join(" ");
            refreshBtn.disabled = false;
            updateBatchButton();
            load();
        })
        .catch(function () {
            refreshBtn.disabled = false;
            updateBatchButton();
        });
}


async function ingest(itemId, button, container, manualText) {
    const checkbox = container.querySelector(".batch-select input");
    if (checkbox) {
        checkbox.checked = false;
        checkbox.disabled = true;
        selectedItems.delete(itemId);
        updateBatchButton();
    }
    button.disabled = true;
    button.textContent = manualText ? "提交中…" : "收录中…";
    const startedAt = Date.now();

    try {
        const response = await fetch(
            API + "/hotspots/items/" + itemId + "/ingest",
            {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ text: manualText || "" })
            }
        );
        if (!response.ok) throw new Error("HTTP " + response.status);

        const state = await pollIngest(itemId, button, container, startedAt);

        // 自动抓取失败：不报错，弹框让用户粘贴正文
        if (state.needs_text) {
            button.disabled = false;
            button.textContent = "等待粘贴正文";
            renderPasteBox(container, itemId, state.reason, button);
            return "needs_text";
        }

        button.textContent = "已收录";
        button.style.borderColor = "#166534";
        button.style.color = "#166534";
        // 笔记 + 主线判定在后台生成 → 轮询 enrich，拿到后再渲染
        if (state.document_id) {
            button.textContent = "分析中…";
            const s = await pollEnrichForHotspot(state.document_id);
            button.textContent = "已收录";
            if (s && s.note) {
                renderNote(container, s.note, state.extract_backend);
            } else if (s && s.error) {
                const fail = document.createElement("div");
                fail.className = "note";
                fail.textContent = "已收录，但分析失败：" + s.error;
                container.appendChild(fail);
            } else {
                renderNote(container, null, state.extract_backend);
            }
            if (!batchRunning) {
                try { await refreshCoverage(); } catch (_) { /* keep ingest result */ }
                statusEl.textContent = "收录完成" + (coverageLabel ? " · " + coverageLabel : "");
            }
            return "done";
        }
        renderNote(container, state.note, state.extract_backend);
        if (!batchRunning) {
            try { await refreshCoverage(); } catch (_) { /* keep ingest result */ }
            statusEl.textContent = "收录完成" + (coverageLabel ? " · " + coverageLabel : "");
        }
        return "done";
    } catch (error) {
        button.disabled = false;
        button.textContent = "重试收录";
        if (checkbox && !batchRunning) checkbox.disabled = false;
        const fail = document.createElement("div");
        fail.className = "note";
        fail.textContent = "收录失败：" + error.message;
        container.appendChild(fail);
        return "error";
    }
}


async function batchIngest() {
    const jobs = Array.from(selectedItems.values());
    if (!jobs.length || batchRunning || refreshBtn.disabled) return;

    selectedItems.clear();
    batchRunning = true;
    updateBatchButton();
    const selectedButtons = new Set(jobs.map(function (job) { return job.button; }));
    jobs.forEach(function (job) { job.button.disabled = true; });
    const otherButtons = Array.from(document.querySelectorAll(".hotspot-ingest"))
        .filter(function (button) { return !selectedButtons.has(button) && !button.disabled; });
    otherButtons.forEach(function (button) { button.disabled = true; });
    const checkboxes = Array.from(document.querySelectorAll(".batch-select input"));
    checkboxes.forEach(function (checkbox) {
        checkbox.checked = false;
        checkbox.disabled = true;
    });
    refreshBtn.disabled = true;
    reloadBtn.disabled = true;
    windowEl.disabled = true;

    let done = 0;
    let needsText = 0;
    let failed = 0;
    for (let index = 0; index < jobs.length; index += 1) {
        const job = jobs[index];
        statusEl.textContent = "批量收录 " + (index + 1) + "/" + jobs.length + "…";
        const result = await ingest(job.itemId, job.button, job.container);
        if (result === "done") {
            done += 1;
            job.completed = true;
        } else if (result === "needs_text") {
            needsText += 1;
            job.needsText = true;
        } else {
            failed += 1;
        }
    }

    batchRunning = false;
    checkboxes.forEach(function (checkbox) { checkbox.disabled = false; });
    jobs.forEach(function (job) {
        if (job.completed || job.needsText) job.checkbox.disabled = true;
    });
    otherButtons.forEach(function (button) { button.disabled = false; });
    refreshBtn.disabled = false;
    reloadBtn.disabled = false;
    windowEl.disabled = false;
    updateBatchButton();

    if (!needsText) await load();
    else if (done) {
        try { await refreshCoverage(); } catch (_) { /* preserve paste forms */ }
    }
    statusEl.textContent = "批量收录结束：成功 " + done + " 条，待粘贴正文 " +
        needsText + " 条，失败 " + failed + " 条" +
        (coverageLabel ? " · " + coverageLabel : "");
}


// 抓不到正文时的兜底：让用户把正文粘进来
function renderPasteBox(container, itemId, reason, button) {
    const old = container.querySelector(".paste-box");
    if (old) old.remove();

    const box = document.createElement("div");
    box.className = "note paste-box";

    const title = document.createElement("h3");
    title.textContent = "自动抓取失败了，请手动粘贴正文";
    box.appendChild(title);

    if (reason) {
        const hint = document.createElement("p");
        hint.textContent = reason;
        hint.style.cssText = "color:#94a3b8;font-size:12px;margin-bottom:8px;";
        box.appendChild(hint);
    }

    const tip = document.createElement("p");
    tip.textContent = "打开原文 → Ctrl+A 全选 → Ctrl+C → 粘贴到下面";
    tip.style.cssText = "color:#64748b;font-size:13px;margin-bottom:8px;";
    box.appendChild(tip);

    const textarea = document.createElement("textarea");
    textarea.rows = 8;
    textarea.placeholder = "把文章正文粘贴到这里（至少 80 字）";
    textarea.style.cssText =
        "width:100%;font-family:inherit;font-size:13px;line-height:1.7;" +
        "border:1px solid #d0d7de;border-radius:8px;padding:10px;margin-bottom:10px;";
    box.appendChild(textarea);

    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:10px;align-items:center;";

    const submit = document.createElement("button");
    submit.textContent = "提交并收录";
    submit.style.cssText =
        "font-size:13px;padding:7px 16px;border-radius:8px;" +
        "border:1px solid #1f2328;background:#1f2328;color:#fff;cursor:pointer;";

    const msg = document.createElement("span");
    msg.style.cssText = "font-size:12px;color:#64748b;";

    submit.addEventListener("click", function () {
        const text = textarea.value.trim();
        if (text.length < 80) {
            msg.textContent = "正文太短（至少 80 字）";
            msg.style.color = "#b91c1c";
            return;
        }
        box.remove();
        ingest(itemId, button, container, text);
    });

    row.appendChild(submit);
    row.appendChild(msg);
    box.appendChild(row);

    container.appendChild(box);
    textarea.focus();
}


// 收录是后台任务，一条文章要一两分钟，这里轮询进度
function pollIngest(itemId, button, container, startedAt) {
    return new Promise(function (resolve, reject) {
        const timer = setInterval(async function () {
            const elapsed = Math.round((Date.now() - startedAt) / 1000);
            try {
                const response = await fetch(
                    API + "/hotspots/items/" + itemId + "/ingest/status"
                );
                const state = await response.json();

                if (state.unknown) {
                    clearInterval(timer);
                    reject(new Error("任务不存在"));
                    return;
                }

                if (state.running) {
                    button.textContent = "收录中 " + elapsed + "s…";
                    return;
                }

                clearInterval(timer);

                if (state.needs_text) {
                    resolve(state);
                    return;
                }
                if (state.error) {
                    reject(new Error(state.error));
                    return;
                }

                resolve(state);
            } catch (error) {
                clearInterval(timer);
                reject(error);
            }
        }, 2000);
    });
}


refreshBtn.addEventListener("click", refresh);
reloadBtn.addEventListener("click", load);
batchBtn.addEventListener("click", batchIngest);
selectAllBtn.addEventListener("click", toggleVisibleSelection);
windowEl.addEventListener("change", load);

load();

// 热点收录后：轮询后台分析（笔记 + 主线判定），完成后返回 {note, status, error}
async function pollEnrichForHotspot(documentId) {
    const deadline = Date.now() + 120000;
    while (Date.now() < deadline) {
        await new Promise(r => setTimeout(r, 3000));
        let s = {};
        try {
            s = await (await fetch(API + "/documents/" + documentId + "/enrich")).json();
        } catch (e) { continue; }
        if (s.state === "done") {
            try {
                const d = await (await fetch(API + "/documents/" + documentId)).json();
                return { note: d.note || null, status: d.status || "", error: "" };
            } catch (e) { return { note: null, status: "", error: "" }; }
        }
        if (s.state === "error") {
            return { note: null, status: "", error: s.error || "未知错误" };
        }
    }
    return { note: null, status: "", error: "" };
}
