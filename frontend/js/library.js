// 知识库页：概览 + 列表 + 详情 + 删除
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const statsEl = document.getElementById("stats");
const listEl = document.getElementById("list");
const qEl = document.getElementById("q");

let DOCS = [];
let TAGS = [];
let ACTIVE_TAG = "";
let SPACES = [];
let UNGROUPED_COUNT = 0;
// null = 全部知识库；0 = 未分组；>0 = 指定知识空间 id
let ACTIVE_SPACE = null;
// 状态筛选："" = 全部；active / pending / skipped
let ACTIVE_STATUS = "";
// 是否在空间下拉里显示已归档空间（仅影响管理/筛选，不影响「全部知识库」检索）
let SHOW_ARCHIVED = false;
// 批量操作：已勾选的文档 id 与当前筛选下可见的文档
let SELECTED = new Set();
let VISIBLE_DOCS = [];
// 服务端搜索/筛选/分页：每次加载 PAGE_LIMIT 篇，可「加载更多」追加
const PAGE_LIMIT = 50;
let TOTAL_DOCS = 0;
let LOAD_SEQ = 0;
let SEARCH_TIMER = null;
let INITIAL_DOC_OPENED = false;
const loadMoreBtn = document.getElementById("load-more");


// ---------------------------------------------------------------- 工具

function hostOf(url) {
    if (!url) return "手动上传";
    const parts = url.split("/");
    return parts.length > 2 ? parts[2].replace("www.", "") : url;
}


function formatTime(value) {
    if (!value) return "";
    // SQLite 的 CURRENT_TIMESTAMP 是 "YYYY-MM-DD HH:MM:SS"（UTC）
    const date = new Date(value.includes("T") ? value : value.replace(" ", "T") + "Z");
    if (Number.isNaN(date.getTime())) return "";
    const minutes = Math.floor((Date.now() - date.getTime()) / 60000);
    if (minutes < 1) return "刚刚";
    if (minutes < 60) return minutes + " 分钟前";
    if (minutes < 1440) return Math.floor(minutes / 60) + " 小时前";
    if (minutes < 1440 * 30) return Math.floor(minutes / 1440) + " 天前";
    return date.toLocaleDateString();
}


// ---------------------------------------------------------------- 概览

async function loadStats() {
    try {
        const response = await fetch(API + "/stats");
        const data = await response.json();

        const cards = [
            { num: data.documents, lbl: "已收录文档" },
            { num: data.chunks, lbl: "知识片段" },
            { num: data.today_new, lbl: "今日新增" },
            { num: data.ingested_items + " / " + data.items, lbl: "热点已收录 / 总数" }
        ];

        statsEl.innerHTML = "";
        cards.forEach(function (card) {
            const box = document.createElement("div");
            box.className = "stat";

            const num = document.createElement("div");
            num.className = "num";
            num.textContent = card.num;

            const lbl = document.createElement("div");
            lbl.className = "lbl";
            lbl.textContent = card.lbl;

            box.appendChild(num);
            box.appendChild(lbl);
            statsEl.appendChild(box);
        });
    } catch (error) {
        statsEl.innerHTML = "";
    }
}


// ---------------------------------------------------------------- 列表

function matches(doc, keyword, tag) {
    if (tag) {
        const want = String(tag).toLowerCase();
        const hit = (doc.tags || []).some(function (item) {
            return String(item).toLowerCase() === want;
        });
        if (!hit) return false;
    }
    if (!keyword) return true;
    const blob = (
        (doc.title || "") + " " +
        (doc.tldr || "") + " " +
        (doc.tags || []).join(" ")
    ).toLowerCase();
    return blob.includes(keyword.toLowerCase());
}


function pruneSelected() {
    const existing = new Set(DOCS.map(function (doc) { return doc.id; }));
    [...SELECTED].forEach(function (id) {
        if (!existing.has(id)) SELECTED.delete(id);
    });
}


function hasActiveFilters() {
    return Boolean(
        qEl.value.trim() || ACTIVE_TAG || ACTIVE_STATUS ||
        (ACTIVE_SPACE !== null && ACTIVE_SPACE > 0)
    );
}


function renderFooter() {
    const footer = document.getElementById("list-footer");
    if (footer) {
        footer.textContent = TOTAL_DOCS
            ? ("已显示 " + DOCS.length + " / 共 " + TOTAL_DOCS + " 篇")
            : "";
    }
    if (loadMoreBtn) {
        loadMoreBtn.style.display = DOCS.length < TOTAL_DOCS ? "" : "none";
    }
}


function renderList() {
    const visible = DOCS;
    VISIBLE_DOCS = visible;
    pruneSelected();

    listEl.innerHTML = "";

    if (!visible.length) {
        let emptyText = "没有匹配的内容";
        if (ACTIVE_TAG) emptyText += "（当前标签：" + ACTIVE_TAG + "）";
        if (!hasActiveFilters()) emptyText = "知识库还是空的。去热点榜收录几篇试试。";
        listEl.innerHTML = '<div class="empty">' + MKAI_HTML.escapeHtml(emptyText) + "</div>";
        updateBulkBar();
        renderFooter();
        return;
    }

    visible.forEach(function (doc) {
        listEl.appendChild(renderCard(doc));
    });
    updateBulkBar();
    renderFooter();
}


function renderCard(doc) {
    const card = document.createElement("div");
    card.className = "card";
    card.dataset.documentId = String(doc.id);
    if (doc.status === "skipped") card.style.opacity = "0.55";

    const selectBox = document.createElement("input");
    selectBox.type = "checkbox";
    selectBox.className = "doc-select";
    selectBox.checked = SELECTED.has(doc.id);
    selectBox.title = "选择这篇文档";
    selectBox.setAttribute("aria-label", "选择文档 " + (doc.title || doc.filename || ("#" + doc.id)));
    selectBox.addEventListener("click", function (e) { e.stopPropagation(); });
    selectBox.addEventListener("change", function () {
        if (selectBox.checked) SELECTED.add(doc.id);
        else SELECTED.delete(doc.id);
        updateBulkBar();
    });
    card.appendChild(selectBox);

    const title = document.createElement("h2");
    title.textContent = doc.title || "（无标题）";
    card.appendChild(title);

    if (doc.recommend) {
        const rec = document.createElement("div");
        rec.className = "tldr";
        rec.style.color = "#15803d";
        rec.textContent = "💡 " + doc.recommend;
        card.appendChild(rec);
    }

    if (doc.tldr && doc.tldr !== doc.recommend) {
        const tldr = document.createElement("div");
        tldr.className = "tldr";
        tldr.textContent = doc.tldr;
        card.appendChild(tldr);
    }

    const meta = document.createElement("div");
    meta.className = "meta";

    (doc.tags || []).slice(0, 4).forEach(function (tag) {
        const chip = document.createElement("span");
        chip.className = "chip tag";
        chip.textContent = tag;
        meta.appendChild(chip);
    });

    if (Number(doc.space_id || 0) > 0) {
        const spaceChip = document.createElement("span");
        spaceChip.className = "chip";
        spaceChip.textContent = "空间：" + spaceName(doc.space_id);
        meta.appendChild(spaceChip);
    }

    const statusLabel = { active: "", pending: "待分类", skipped: "已跳过" }[doc.status] || "";
    const enrichLabel = { pending: "分析中…", running: "分析中…",
                          error: "分析失败" }[doc.enrich] || "";
    [
        enrichLabel,
        statusLabel,
        doc.domain || "",
        doc.difficulty || "",
        hostOf(doc.source_url),
        doc.chunk_count + " 个片段",
        doc.published_at ? "发布 " + formatTime(doc.published_at) : "",
        doc.created_at ? "收录 " + formatTime(doc.created_at) : "",
        doc.has_note ? "" : "无笔记"
    ].filter(Boolean).forEach(function (text) {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = text;
        meta.appendChild(chip);
    });

    card.appendChild(meta);

    // 待分类内容：给「收录 / 跳过」按钮（分析中先不给，等结果出来）
    if (doc.status === "pending" && doc.enrich !== "pending" && doc.enrich !== "running") {
        const bar = document.createElement("div");
        bar.className = "feedback-bar";
        const accept = document.createElement("button");
        accept.textContent = "收录";
        accept.addEventListener("click", async function (e) {
            e.stopPropagation();
            await fetch(API + "/documents/" + doc.id + "/status", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ status: "active" }),
            });
            load();
        });
        const skip = document.createElement("button");
        skip.textContent = "跳过";
        skip.addEventListener("click", async function (e) {
            e.stopPropagation();
            await fetch(API + "/documents/" + doc.id + "/status", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ status: "skipped" }),
            });
            load();
        });
        bar.appendChild(accept);
        bar.appendChild(skip);
        card.appendChild(bar);
    }

    card.addEventListener("click", function () {
        toggleDetail(doc, card);
    });

    return card;
}


// ---------------------------------------------------------------- 详情

async function toggleDetail(doc, card) {
    const existing = card.querySelector(".detail");
    if (existing) {
        existing.remove();
        return;
    }

    const detail = document.createElement("div");
    detail.className = "detail";
    detail.textContent = "加载中…";
    card.appendChild(detail);

    // 点详情里的链接/按钮不要触发卡片折叠
    detail.addEventListener("click", function (event) {
        event.stopPropagation();
    });

    try {
        const response = await fetch(API + "/documents/" + doc.id);
        if (!response.ok) throw new Error("HTTP " + response.status);
        const data = await response.json();

        detail.innerHTML = "";
        renderNote(detail, data);
        renderParseMeta(detail, data);
        renderRaw(detail, data);
        renderChunks(detail, data);
        renderSpaceSelect(detail, data);
        renderActions(detail, data, card);
        renderWatch(detail, data);
        renderRelated(detail, data);
    } catch (error) {
        detail.textContent = "加载失败：" + error.message;
    }
}


function renderNote(container, data) {
    const note = data.note;
    if (!note) {
        const empty = document.createElement("p");
        empty.className = "msg";
        empty.textContent = "这篇没有 AI 笔记（可能是早期上传的）。";
        container.appendChild(empty);

        const addBtn = document.createElement("button");
        addBtn.className = "note-edit-btn";
        addBtn.textContent = "添加笔记";
        addBtn.addEventListener("click", function () { showNoteEditor(container, data); });
        container.appendChild(addBtn);
        return;
    }

    const block = document.createElement("div");
    block.className = "note-block";

    if (note.problem) {
        const p = document.createElement("p");
        p.className = "problem";
        p.textContent = "解决的问题：" + note.problem;
        block.appendChild(p);
    }

    if (Array.isArray(note.points) && note.points.length) {
        const heading = document.createElement("h3");
        heading.textContent = "核心知识点";
        block.appendChild(heading);

        const ul = document.createElement("ul");
        note.points.forEach(function (point) {
            const li = document.createElement("li");
            li.textContent = point;
            ul.appendChild(li);
        });
        block.appendChild(ul);
    }

    if (note.lecture) {
        const heading = document.createElement("h3");
        heading.textContent = "讲解";
        block.appendChild(heading);

        const lecture = document.createElement("div");
        lecture.className = "lecture";
        lecture.textContent = note.lecture;
        block.appendChild(lecture);
    }

    container.appendChild(block);

    const editBtn = document.createElement("button");
    editBtn.className = "note-edit-btn";
    editBtn.textContent = "编辑笔记";
    editBtn.addEventListener("click", function () { showNoteEditor(container, data); });
    container.appendChild(editBtn);
}


function showNoteEditor(container, data) {
    const note = data.note || {};

    const box = document.createElement("div");
    box.className = "note-editor";

    function addField(labelText, el) {
        const label = document.createElement("label");
        label.textContent = labelText;
        label.appendChild(el);
        box.appendChild(label);
        return el;
    }

    const tldr = document.createElement("input");
    tldr.value = note.tldr || "";
    addField("一句话（tldr）", tldr);

    const problem = document.createElement("input");
    problem.value = note.problem || "";
    addField("解决的问题", problem);

    const points = document.createElement("textarea");
    points.rows = 4;
    points.value = (note.points || []).join("\n");
    addField("核心知识点（每行一条）", points);

    const lecture = document.createElement("textarea");
    lecture.rows = 5;
    lecture.value = note.lecture || "";
    addField("讲解", lecture);

    const tags = document.createElement("input");
    tags.value = (note.tags || []).join(", ");
    addField("标签（逗号分隔）", tags);

    const save = document.createElement("button");
    save.textContent = "保存";
    const cancel = document.createElement("button");
    cancel.textContent = "取消";
    box.appendChild(save);
    box.appendChild(cancel);

    const msg = document.createElement("div");
    msg.className = "msg";
    box.appendChild(msg);

    cancel.addEventListener("click", function () { box.remove(); });
    save.addEventListener("click", async function () {
        const payload = {
            tldr: tldr.value.trim(),
            problem: problem.value.trim(),
            points: points.value.split("\n").map(function (s) { return s.trim(); }).filter(Boolean),
            lecture: lecture.value.trim(),
            tags: tags.value.split(/[,，]/).map(function (s) { return s.trim(); }).filter(Boolean),
        };
        save.disabled = true;
        try {
            const resp = await fetch(API + "/documents/" + data.id + "/note", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const res = await resp.json();
            if (!resp.ok) throw new Error(res.detail || ("HTTP " + resp.status));

            data.note = res.note;
            data.has_note = true;
            data.tldr = res.note && res.note.tldr;
            data.tags = (res.note && res.note.tags) || [];
            msg.textContent = "已保存";
            msg.style.color = "#15803d";
            container.innerHTML = "";
            renderNote(container, data);
            renderRaw(container, data);
            renderActions(container, data, container.parentElement);
            renderRelated(container, data);
            renderList();   // 列表项的「无笔记」标签也要刷新
        } catch (error) {
            msg.textContent = "保存失败：" + error.message;
            save.disabled = false;
        }
    });

    container.appendChild(box);
}


// 解析元数据与提示：PDF 页数 / OCR / 表格数 / warnings（文本展示，避免注入）
function renderParseMeta(container, data) {
    const meta = data.parse_meta;
    if (!meta || typeof meta !== "object") return;
    const warnings = Array.isArray(meta.warnings) ? meta.warnings : [];
    const infoParts = [];
    if (meta.pages) infoParts.push("页数 " + meta.pages);
    if (meta.ocr) infoParts.push("已 OCR");
    if (meta.tables) infoParts.push("表格 " + meta.tables + " 个");
    if (!infoParts.length && !warnings.length) return;

    const box = document.createElement("div");
    box.className = "msg";
    box.style.marginTop = "8px";
    if (infoParts.length) {
        const info = document.createElement("div");
        info.textContent = "解析信息：" + infoParts.join(" · ");
        box.appendChild(info);
    }
    if (warnings.length) {
        const warn = document.createElement("div");
        warn.style.color = "#b45309";
        warn.textContent = "解析提示：" + warnings.join("；");
        box.appendChild(warn);
    }
    container.appendChild(box);
}


// 原文折叠：默认收起，几千字不该盖过笔记
function renderRaw(container, data) {
    if (!data.content) return;

    const details = document.createElement("details");
    details.className = "raw";

    const summary = document.createElement("summary");
    summary.textContent = "查看原文（" + data.content.length + " 字）";
    details.appendChild(summary);

    const pre = document.createElement("pre");
    pre.textContent = data.content;
    details.appendChild(pre);

    container.appendChild(details);
}


// kotaemon / WeKnora 式 chunk 预览：懒加载 /documents/{id}/chunks，展示序号/字数/正文
function renderChunks(container, data) {
    if (!data.chunk_count) return;
    const details = document.createElement("details");
    details.className = "raw";
    details.id = "chunk-view";
    const summary = document.createElement("summary");
    summary.textContent = "查看分块（" + data.chunk_count + " 个）";
    details.appendChild(summary);
    const box = document.createElement("div");
    box.className = "chunk-view-list";
    box.textContent = "展开后加载…";
    details.appendChild(box);
    let loaded = false, loading = false;
    details.addEventListener("toggle", async function () {
        if (!details.open || loaded || loading) return;
        loading = true;
        box.textContent = "加载分块中…";
        try {
            const resp = await fetch(API + "/documents/" + data.id + "/chunks");
            const payload = await resp.json();
            if (!resp.ok) throw new Error(payload.detail || ("HTTP " + resp.status));
            box.textContent = "";
            (payload.chunks || []).forEach(function (chunk) {
                const item = document.createElement("div");
                item.className = "search-result-item";
                const head = document.createElement("div");
                head.className = "search-result-head";
                const title = document.createElement("strong");
                title.textContent = "分块 #" + (Number(chunk.chunk_index) + 1);
                head.appendChild(title);
                const n = document.createElement("span");
                n.className = "msg";
                n.textContent = (chunk.content || "").length + " 字";
                head.appendChild(n);
                item.appendChild(head);
                const text = document.createElement("div");
                text.textContent = chunk.content || "";
                item.appendChild(text);
                box.appendChild(item);
            });
            if (!payload.chunks || !payload.chunks.length) box.textContent = "这篇文档还没有分块";
            loaded = true;
        } catch (error) {
            box.textContent = "加载失败：" + error.message;
        } finally {
            loading = false;
        }
    });
    container.appendChild(details);
}


function askAboutDocument(doc) {
    SELECTED.clear();
    SELECTED.add(doc.id);
    document.querySelectorAll(".card[data-document-id]").forEach(function (cardEl) {
        const box = cardEl.querySelector(".doc-select");
        if (box) box.checked = SELECTED.has(Number(cardEl.dataset.documentId));
    });
    updateBulkBar();
    if (kbAskPanel) kbAskPanel.open = true;
    if (kbAskInput) {
        kbAskInput.focus();
        kbAskInput.scrollIntoView({ behavior: "smooth", block: "center" });
    }
    const scope = document.getElementById("kb-ask-scope");
    if (scope) scope.textContent = kbAskScopeText();
}

function renderActions(container, data, card) {
    const actions = document.createElement("div");
    actions.className = "actions";

    if (data.source_url) {
        const safeUrl = MKAI_HTML.safeHttpUrl(data.source_url);
        if (safeUrl) {
            const link = document.createElement("a");
            link.href = safeUrl;
            link.target = "_blank";
            link.rel = "noreferrer";
            link.textContent = "打开原文链接 ↗";
            actions.appendChild(link);
        }
    }

    const askBtn = document.createElement("button");
    askBtn.type = "button";
    askBtn.textContent = "💬 就这篇提问";
    askBtn.title = "只针对这篇文档提问（Open Notebook 风格单篇深聊）";
    askBtn.addEventListener("click", function () { askAboutDocument(data); });
    actions.appendChild(askBtn);

    const del = document.createElement("button");
    del.textContent = "删除这篇";
    del.addEventListener("click", function () {
        removeDocument(data, card, del);
    });
    actions.appendChild(del);

    const msg = document.createElement("span");
    msg.className = "msg";

    const reBtn = document.createElement("button");
    reBtn.textContent = "重新生成笔记";
    reBtn.addEventListener("click", async function () {
        reBtn.disabled = true;
        msg.textContent = "已提交，正在重新生成笔记…";
        try {
            const resp = await fetch(API + "/documents/" + data.id + "/reanalyze", {
                method: "POST",
            });
            const result = await resp.json();
            if (!resp.ok) throw new Error(result.detail || ("HTTP " + resp.status));
            msg.textContent = "已提交，笔记与分类判定会在后台重新生成，稍后点「刷新」查看";
        } catch (error) {
            msg.textContent = "提交失败：" + error.message;
            reBtn.disabled = false;
        }
    });
    actions.appendChild(reBtn);
    actions.appendChild(msg);

    container.appendChild(actions);
}


// ---------------------------------------------------------------- 更新监视（document watch）

function renderWatch(container, data) {
    if (!data.source_url) return;
    const box = document.createElement("div");
    box.className = "note-block";
    container.appendChild(box);
    refreshWatchBox(box, data);
}

async function refreshWatchBox(box, data) {
    box.innerHTML = "";
    const heading = document.createElement("h3");
    heading.textContent = "更新监视";
    box.appendChild(heading);
    const info = document.createElement("div");
    info.className = "msg";
    info.textContent = "读取中…";
    box.appendChild(info);
    let watch = null;
    try {
        const resp = await fetch(API + "/documents/" + data.id + "/watch");
        const j = await resp.json();
        watch = j.watch || null;
    } catch (e) {
        info.textContent = "读取监视状态失败：" + e.message;
        return;
    }
    if (watch && watch.enabled) {
        info.textContent = "已开启 · 每 " + watch.interval_minutes + " 分钟检查 · 上次同步 "
            + (watch.last_synced_at || "—") + " · 下次 " + (watch.next_sync_at || "—")
            + " · 失败 " + (watch.fail_count || 0) + "/5";
        const stop = document.createElement("button");
        stop.type = "button";
        stop.textContent = "停止监视";
        stop.addEventListener("click", async function () {
            await fetch(API + "/watches/" + watch.id, { method: "DELETE" });
            refreshWatchBox(box, data);
        });
        box.appendChild(stop);
    } else if (watch) {
        info.textContent = "已停止" + (watch.last_error ? "：" + watch.last_error : "");
        const again = document.createElement("button");
        again.type = "button";
        again.textContent = "重新开启监视";
        again.addEventListener("click", async function () {
            await fetch(API + "/documents/" + data.id + "/watch", { method: "POST" });
            refreshWatchBox(box, data);
        });
        box.appendChild(again);
    } else {
        info.textContent = "未监视。开启后每 30 分钟重新抓原文，内容变了会新增一篇更新文档。";
        const go = document.createElement("button");
        go.type = "button";
        go.textContent = "监视此文档更新（30 分钟）";
        go.addEventListener("click", async function () {
            const resp = await fetch(API + "/documents/" + data.id + "/watch", { method: "POST" });
            const j = await resp.json().catch(function () { return {}; });
            if (!resp.ok) { alert("开启失败：" + (j.detail || ("HTTP " + resp.status))); return; }
            refreshWatchBox(box, data);
        });
        box.appendChild(go);
    }
}


// 相关文档：按文档平均向量找相似内容，可点击定位到对应文档
function renderRelated(container, data) {
    const box = document.createElement("div");
    box.className = "note-block";
    const heading = document.createElement("h3");
    heading.textContent = "相关文档";
    box.appendChild(heading);

    const list = document.createElement("div");
    list.className = "msg";
    list.textContent = "查找中…";
    box.appendChild(list);
    container.appendChild(box);

    fetch(API + "/documents/" + data.id + "/related?top_k=5")
        .then(function (response) {
            if (!response.ok) throw new Error("HTTP " + response.status);
            return response.json();
        })
        .then(function (res) {
            list.innerHTML = "";
            const items = res.related || [];
            if (!items.length) {
                list.textContent = "暂无相关文档（知识库内容较少或还没有向量）。";
                return;
            }
            items.forEach(function (item) {
                const row = document.createElement("div");
                row.style.cssText = "display:flex;align-items:center;gap:10px;margin:5px 0;font-size:13px;";
                const title = document.createElement("span");
                title.textContent = item.title || ("文档 #" + item.document_id);
                row.appendChild(title);
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "open-document-btn";
                btn.textContent = "查看";
                btn.addEventListener("click", function () {
                    openDocumentFromSearch(item.document_id);
                });
                row.appendChild(btn);
                list.appendChild(row);
            });
        })
        .catch(function () { list.textContent = "相关文档加载失败"; });
}


// ---------------------------------------------------------------- 删除

async function removeDocument(data, card, button) {
    const ok = confirm(
        "确定删除「" + (data.title || data.filename) + "」？\n" +
        "会同时删掉它的全部知识片段，不可恢复。"
    );
    if (!ok) return;

    button.disabled = true;
    button.textContent = "删除中…";

    try {
        const response = await fetch(API + "/documents/" + data.id, { method: "DELETE" });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "HTTP " + response.status);

        DOCS = DOCS.filter(function (doc) { return doc.id !== data.id; });
        renderList();
        loadStats();
    } catch (error) {
        button.disabled = false;
        button.textContent = "删除这篇";
        alert("删除失败：" + error.message);
    }
}


// ---------------------------------------------------------------- 批量操作

function updateBulkBar() {
    const countEl = document.getElementById("bulk-count");
    const selectAll = document.getElementById("bulk-select-all");
    const moveBtn = document.getElementById("bulk-move");
    const delBtn = document.getElementById("bulk-delete");
    const addTagsBtn = document.getElementById("bulk-add-tags");
    const removeTagsBtn = document.getElementById("bulk-remove-tags");
    const n = SELECTED.size;
    if (countEl) countEl.textContent = "已选 " + n + " 篇";
    if (moveBtn) moveBtn.disabled = n === 0;
    if (delBtn) delBtn.disabled = n === 0;
    if (addTagsBtn) addTagsBtn.disabled = n === 0;
    if (removeTagsBtn) removeTagsBtn.disabled = n === 0;
    if (selectAll) {
        const visibleIds = VISIBLE_DOCS.map(function (doc) { return doc.id; });
        const selectedVisible = visibleIds.filter(function (id) { return SELECTED.has(id); }).length;
        selectAll.checked = visibleIds.length > 0 && selectedVisible === visibleIds.length;
        selectAll.indeterminate = selectedVisible > 0 && selectedVisible < visibleIds.length;
        selectAll.disabled = visibleIds.length === 0;
    }
}


function renderBulkSpaceOptions() {
    const select = document.getElementById("bulk-space");
    if (!select) return;
    const prev = select.value;
    select.innerHTML = "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "移动到空间…";
    select.appendChild(placeholder);
    const ungrouped = document.createElement("option");
    ungrouped.value = "0";
    ungrouped.textContent = "未分组";
    select.appendChild(ungrouped);
    visibleSpaces().forEach(function (item) {
        const opt = document.createElement("option");
        opt.value = String(item.id);
        opt.textContent = item.name + (item.archived ? "（已归档）" : "");
        select.appendChild(opt);
    });
    if (prev && [...select.options].some(function (o) { return o.value === prev; })) {
        select.value = prev;
    } else {
        select.value = "";
    }
}


async function bulkMoveSelected() {
    const msg = document.getElementById("bulk-msg");
    const spaceSel = document.getElementById("bulk-space");
    const ids = Array.from(SELECTED);
    if (!ids.length) return;
    if (!spaceSel || spaceSel.value === "") {
        if (msg) msg.textContent = "请先选择要移动到的知识空间";
        return;
    }
    const target = Number(spaceSel.value);
    const label = target === 0 ? "未分组" : spaceName(target);
    if (msg) msg.textContent = "移动中…";
    try {
        const resp = await fetch(API + "/documents/bulk", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ids: ids, action: "move_space", space_id: target }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        SELECTED = new Set();
        if (msg) msg.textContent = "已移动 " + (data.affected || 0) + " 篇到「" + label + "」";
        await load();
        loadStats();
    } catch (error) {
        if (msg) msg.textContent = "批量移动失败：" + error.message;
    }
}


function parseBulkTagsFromInput() {
    const input = document.getElementById("bulk-tags");
    const raw = input ? input.value : "";
    const out = [];
    raw.split(/[,，]/).forEach(function (part) {
        const tag = part.replace(/\s+/g, " ").trim();
        if (tag && out.indexOf(tag) === -1) out.push(tag);
    });
    return out;
}


async function bulkApplyTags(action) {
    const msg = document.getElementById("bulk-msg");
    const input = document.getElementById("bulk-tags");
    const ids = Array.from(SELECTED);
    if (!ids.length) return;
    const tags = parseBulkTagsFromInput();
    if (!tags.length) {
        if (msg) msg.textContent = "请先输入标签（多个用逗号分隔）";
        return;
    }
    if (tags.length > 20) {
        if (msg) msg.textContent = "一次最多 20 个标签";
        return;
    }
    const isAdd = action === "add_tags";
    if (msg) msg.textContent = isAdd ? "加标签中…" : "去标签中…";
    try {
        const resp = await fetch(API + "/documents/bulk", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ids: ids, action: action, tags: tags }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        SELECTED = new Set();
        if (input) input.value = "";
        let text = "已为 " + (data.affected || 0) + " 篇文档" +
            (isAdd ? "加标签" : "移除标签") + "：" + tags.join("、");
        if (data.limited) {
            text += "（" + data.limited + " 篇因标签超过 20 个被跳过）";
        }
        if (msg) msg.textContent = text;
        await load();
        loadStats();
    } catch (error) {
        if (msg) msg.textContent = (isAdd ? "批量加标签失败：" : "批量去标签失败：") + error.message;
    }
}


async function bulkDeleteSelected() {
    const msg = document.getElementById("bulk-msg");
    const ids = Array.from(SELECTED);
    if (!ids.length) return;
    if (!confirm("确定删除选中的 " + ids.length + " 篇文档？\n" +
                 "会同时删掉它们的全部知识片段，不可恢复。")) return;
    if (msg) msg.textContent = "删除中…";
    try {
        const resp = await fetch(API + "/documents/bulk", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ids: ids, action: "delete" }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        SELECTED = new Set();
        if (msg) msg.textContent = "已删除 " + (data.affected || 0) + " 篇文档";
        await load();
        loadStats();
    } catch (error) {
        if (msg) msg.textContent = "批量删除失败：" + error.message;
    }
}


const bulkSelectAllEl = document.getElementById("bulk-select-all");
if (bulkSelectAllEl) {
    bulkSelectAllEl.addEventListener("change", function () {
        VISIBLE_DOCS.forEach(function (doc) {
            if (bulkSelectAllEl.checked) SELECTED.add(doc.id);
            else SELECTED.delete(doc.id);
        });
        renderList();
    });
}
const bulkMoveBtnEl = document.getElementById("bulk-move");
if (bulkMoveBtnEl) bulkMoveBtnEl.addEventListener("click", bulkMoveSelected);
const bulkDeleteBtnEl = document.getElementById("bulk-delete");
if (bulkDeleteBtnEl) bulkDeleteBtnEl.addEventListener("click", bulkDeleteSelected);
const bulkAddTagsBtnEl = document.getElementById("bulk-add-tags");
if (bulkAddTagsBtnEl) {
    bulkAddTagsBtnEl.addEventListener("click", function () { bulkApplyTags("add_tags"); });
}
const bulkRemoveTagsBtnEl = document.getElementById("bulk-remove-tags");
if (bulkRemoveTagsBtnEl) {
    bulkRemoveTagsBtnEl.addEventListener("click", function () { bulkApplyTags("remove_tags"); });
}
const bulkTagsInputEl = document.getElementById("bulk-tags");
if (bulkTagsInputEl) {
    bulkTagsInputEl.addEventListener("keydown", function (event) {
        if (event.key === "Enter") {
            event.preventDefault();
            bulkApplyTags("add_tags");
        }
    });
}
updateBulkBar();


// ---------------------------------------------------------------- 知识空间

function spaceName(spaceId) {
    const id = Number(spaceId || 0);
    if (!id) return "未分组";
    const found = SPACES.find(function (item) { return Number(item.id) === id; });
    return found ? found.name : "空间 #" + id;
}


function visibleSpaces() {
    return SPACES.filter(function (item) { return SHOW_ARCHIVED || !item.archived; });
}


function activeSpaceRecord() {
    if (ACTIVE_SPACE === null || ACTIVE_SPACE <= 0) return null;
    return SPACES.find(function (item) { return Number(item.id) === ACTIVE_SPACE; }) || null;
}


function documentsQuery(offset) {
    const params = new URLSearchParams();
    if (ACTIVE_SPACE !== null) params.set("space_id", String(ACTIVE_SPACE));
    const keyword = qEl.value.trim();
    if (keyword) params.set("q", keyword);
    if (ACTIVE_STATUS) params.set("status", ACTIVE_STATUS);
    if (ACTIVE_TAG) params.set("tag", ACTIVE_TAG);
    if (PAGE_LIMIT > 0) params.set("limit", String(PAGE_LIMIT));
    if (offset && offset > 0) params.set("offset", String(offset));
    const query = params.toString();
    return query ? "?" + query : "";
}


async function loadSpaces() {
    try {
        // 取全部（含归档）用于名称显示/文档归属下拉；筛选器按 SHOW_ARCHIVED 决定是否展示
        const response = await fetch(API + "/spaces?include_archived=1");
        if (!response.ok) throw new Error("HTTP " + response.status);
        const data = await response.json();
        SPACES = data.spaces || [];
        UNGROUPED_COUNT = data.ungrouped || 0;
    } catch (error) {
        SPACES = [];
        UNGROUPED_COUNT = 0;
    }
    if (ACTIVE_SPACE !== null && ACTIVE_SPACE > 0 &&
        !visibleSpaces().some(function (item) { return Number(item.id) === ACTIVE_SPACE; })) {
        ACTIVE_SPACE = null;
    }
}


function renderSpaceFilter() {
    const select = document.getElementById("space-filter");
    const delBtn = document.getElementById("space-delete");
    const renameBtn = document.getElementById("space-rename");
    const upBtn = document.getElementById("space-up");
    const downBtn = document.getElementById("space-down");
    const archiveBtn = document.getElementById("space-archive");
    if (!select) return;
    select.innerHTML = "";
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "全部知识库";
    select.appendChild(allOpt);
    const ungroupedOpt = document.createElement("option");
    ungroupedOpt.value = "0";
    ungroupedOpt.textContent = "未分组 (" + UNGROUPED_COUNT + ")";
    select.appendChild(ungroupedOpt);
    visibleSpaces().forEach(function (item) {
        const opt = document.createElement("option");
        opt.value = String(item.id);
        opt.textContent = item.name + " (" + (item.document_count || 0) + ")"
            + (item.archived ? " · 已归档" : "");
        select.appendChild(opt);
    });
    select.value = ACTIVE_SPACE === null ? "" : String(ACTIVE_SPACE);
    const current = activeSpaceRecord();
    const hasSpace = ACTIVE_SPACE !== null && ACTIVE_SPACE > 0 && Boolean(current);
    if (delBtn) delBtn.hidden = !hasSpace;
    if (renameBtn) renameBtn.hidden = !hasSpace;
    const activeList = SPACES.filter(function (item) { return !item.archived; })
        .sort(function (a, b) {
            return (Number(a.sort_order) || 0) - (Number(b.sort_order) || 0)
                || Number(a.id) - Number(b.id);
        });
    const activeIdx = current ? activeList.findIndex(function (item) {
        return Number(item.id) === Number(current.id);
    }) : -1;
    if (upBtn) {
        upBtn.hidden = !hasSpace || current.archived;
        upBtn.disabled = activeIdx <= 0;
    }
    if (downBtn) {
        downBtn.hidden = !hasSpace || current.archived;
        downBtn.disabled = activeIdx < 0 || activeIdx >= activeList.length - 1;
    }
    if (archiveBtn) {
        archiveBtn.hidden = !hasSpace;
        archiveBtn.textContent = current && current.archived ? "恢复" : "归档";
    }
    renderBulkSpaceOptions();
}


async function createSpace() {
    const input = document.getElementById("space-name");
    const msg = document.getElementById("space-msg");
    if (!input || !msg) return;
    const name = input.value.trim();
    if (!name) {
        msg.textContent = "请输入知识空间名称";
        return;
    }
    msg.textContent = "创建中…";
    try {
        const response = await fetch(API + "/spaces", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: name }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
        input.value = "";
        msg.textContent = "已创建知识空间「" + data.name + "」";
        await loadSpaces();
        renderSpaceFilter();
    } catch (error) {
        msg.textContent = "创建失败：" + error.message;
    }
}


async function renameActiveSpace() {
    if (ACTIVE_SPACE === null || ACTIVE_SPACE <= 0) return;
    const current = spaceName(ACTIVE_SPACE);
    const name = prompt("把知识空间「" + current + "」改成：", current);
    if (name === null) return; // 用户取消
    const trimmed = (name || "").trim();
    if (!trimmed) {
        alert("知识空间名称不能为空");
        return;
    }
    const msg = document.getElementById("space-msg");
    if (msg) msg.textContent = "改名中…";
    try {
        const response = await fetch(API + "/spaces/" + ACTIVE_SPACE, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: trimmed }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
        if (msg) msg.textContent = "已改名为「" + data.name + "」";
        await loadSpaces();
        renderSpaceFilter();
    } catch (error) {
        if (msg) msg.textContent = "改名失败：" + error.message;
    }
}


async function deleteActiveSpace() {
    if (ACTIVE_SPACE === null || ACTIVE_SPACE <= 0) return;
    const label = spaceName(ACTIVE_SPACE);
    if (!confirm("确定删除知识空间「" + label + "」？\n空间内文档会移回未分组，不会被删除。")) return;
    const msg = document.getElementById("space-msg");
    try {
        const response = await fetch(API + "/spaces/" + ACTIVE_SPACE, { method: "DELETE" });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
        if (msg) msg.textContent = "已删除知识空间「" + label + "」";
        ACTIVE_SPACE = null;
        await loadSpaces();
        renderSpaceFilter();
        await load();
    } catch (error) {
        if (msg) msg.textContent = "删除失败：" + error.message;
    }
}


async function moveActiveSpace(delta) {
    const current = activeSpaceRecord();
    if (!current || current.archived) return;
    const active = SPACES.filter(function (item) { return !item.archived; })
        .sort(function (a, b) {
            return (Number(a.sort_order) || 0) - (Number(b.sort_order) || 0)
                || Number(a.id) - Number(b.id);
        });
    const idx = active.findIndex(function (item) { return Number(item.id) === Number(current.id); });
    const target = idx + delta;
    if (idx < 0 || target < 0 || target >= active.length) return;

    const order = active.map(function (item) { return item.id; });
    order.splice(idx, 1);
    order.splice(target, 0, current.id);
    const msg = document.getElementById("space-msg");
    if (msg) msg.textContent = "调整排序中…";
    try {
        for (let i = 0; i < order.length; i++) {
            const response = await fetch(API + "/spaces/" + order[i], {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ sort_order: i }),
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
        }
        await loadSpaces();
        renderSpaceFilter();
        if (msg) msg.textContent = delta < 0 ? "已上移" : "已下移";
    } catch (error) {
        if (msg) msg.textContent = "调整排序失败：" + error.message;
    }
}


async function toggleArchiveActiveSpace() {
    const current = activeSpaceRecord();
    if (!current) return;
    const next = !current.archived;
    if (next && !confirm("归档知识空间「" + current.name + "」？\n归档后默认在空间列表隐藏，不影响「全部知识库」检索和其中文档。")) {
        return;
    }
    const msg = document.getElementById("space-msg");
    if (msg) msg.textContent = next ? "归档中…" : "恢复中…";
    try {
        const response = await fetch(API + "/spaces/" + current.id, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ archived: next }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
        if (msg) msg.textContent = next
            ? "已归档知识空间「" + data.name + "」"
            : "已恢复知识空间「" + data.name + "」";
        if (next) ACTIVE_SPACE = null;
        await loadSpaces();
        renderSpaceFilter();
        if (next) await load();
    } catch (error) {
        if (msg) msg.textContent = (next ? "归档失败：" : "恢复失败：") + error.message;
    }
}


function renderSpaceSelect(container, data) {
    const bar = document.createElement("div");
    bar.className = "actions";

    const label = document.createElement("label");
    label.style.cssText = "font-size:12px;color:#656d76;display:inline-flex;align-items:center;gap:6px;";
    label.textContent = "所属知识空间 ";
    const select = document.createElement("select");
    select.setAttribute("aria-label", "所属知识空间");
    select.style.cssText = "font-size:12px;padding:4px 8px;border:1px solid #d0d7de;border-radius:7px;font-family:inherit;background:#fff;";
    [{ id: 0, name: "未分组" }].concat(SPACES).forEach(function (item) {
        const opt = document.createElement("option");
        opt.value = String(item.id);
        opt.textContent = item.name + (item.archived ? "（已归档）" : "");
        select.appendChild(opt);
    });
    select.value = String(Number(data.space_id || 0));
    label.appendChild(select);
    bar.appendChild(label);

    const msg = document.createElement("span");
    msg.className = "msg";
    bar.appendChild(msg);

    select.addEventListener("change", async function () {
        const target = Number(select.value || 0);
        msg.textContent = "保存中…";
        try {
            const response = await fetch(API + "/documents/" + data.id + "/space", {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ space_id: target }),
            });
            const res = await response.json();
            if (!response.ok) throw new Error(res.detail || ("HTTP " + response.status));
            data.space_id = res.space_id;
            const doc = DOCS.find(function (item) { return Number(item.id) === Number(data.id); });
            if (doc) doc.space_id = res.space_id;
            msg.textContent = "已更新";
            await loadSpaces();
            renderSpaceFilter();
            renderList();
        } catch (error) {
            msg.textContent = "保存失败：" + error.message;
            select.value = String(Number(data.space_id || 0));
        }
    });

    container.appendChild(bar);
}


// ---------------------------------------------------------------- 标签筛选

function renderTagFilter() {
    const bar = document.getElementById("tag-filter");
    if (!bar) return;
    bar.innerHTML = "";
    if (!TAGS.length) return;
    if (ACTIVE_TAG && !TAGS.some(function (item) {
        return item.tag.toLowerCase() === ACTIVE_TAG.toLowerCase();
    })) {
        ACTIVE_TAG = "";
    }
    TAGS.slice(0, 16).forEach(function (item) {
        const chip = document.createElement("button");
        chip.type = "button";
        const active = ACTIVE_TAG && item.tag.toLowerCase() === ACTIVE_TAG.toLowerCase();
        chip.className = "tag-filter-chip" + (active ? " active" : "");
        chip.textContent = item.tag + " (" + item.count + ")";
        chip.setAttribute("aria-pressed", active ? "true" : "false");
        chip.addEventListener("click", function () {
            ACTIVE_TAG = (ACTIVE_TAG && ACTIVE_TAG.toLowerCase() === item.tag.toLowerCase())
                ? ""
                : item.tag;
            renderTagFilter();
            load();
        });
        bar.appendChild(chip);
    });
}


function renderSourceOptions() {
    const options = document.getElementById("semantic-source-options");
    if (!options) return;
    const helper = window.MKAI_SEARCH_FILTERS;
    if (!helper) return;
    options.innerHTML = "";
    helper.sourceDomains(DOCS).forEach(function (domain) {
        const option = document.createElement("option");
        option.value = domain;
        options.appendChild(option);
    });
}


function renderTagOptions() {
    const options = document.getElementById("semantic-tag-options");
    if (!options) return;
    options.innerHTML = "";
    TAGS.forEach(function (item) {
        const option = document.createElement("option");
        option.value = item.tag;
        options.appendChild(option);
    });
}


async function loadTags() {
    try {
        const response = await fetch(API + "/tags?limit=100");
        if (!response.ok) throw new Error("HTTP " + response.status);
        const data = await response.json();
        TAGS = data.tags || [];
    } catch (error) {
        const counts = {};
        DOCS.forEach(function (doc) {
            (doc.tags || []).forEach(function (tag) {
                const name = String(tag || "").trim();
                if (!name) return;
                counts[name] = (counts[name] || 0) + 1;
            });
        });
        TAGS = Object.keys(counts).map(function (tag) {
            return { tag: tag, count: counts[tag] };
        }).sort(function (a, b) {
            return b.count - a.count || a.tag.localeCompare(b.tag);
        });
    }
    renderTagFilter();
    renderTagOptions();
}


// ---------------------------------------------------------------- 标签管理（重命名/删除）

const tagManageToggle = document.getElementById("tag-manage-toggle");
const tagManagePanel = document.getElementById("tag-manage-panel");
const tagManageMsg = document.getElementById("tag-manage-msg");
const tagOldInput = document.getElementById("tag-old");
const tagNewInput = document.getElementById("tag-new");
const tagDeleteInput = document.getElementById("tag-delete");


function setTagManageMsg(text, isErr) {
    if (!tagManageMsg) return;
    tagManageMsg.textContent = text || "";
    tagManageMsg.style.color = isErr ? "#b91c1c" : "#15803d";
}


async function renameTag() {
    const oldName = (tagOldInput ? tagOldInput.value : "").trim();
    const newName = (tagNewInput ? tagNewInput.value : "").trim();
    if (!oldName) {
        setTagManageMsg("请输入要重命名的旧标签", true);
        return;
    }
    if (!newName) {
        setTagManageMsg("请输入新标签名", true);
        return;
    }
    try {
        const resp = await fetch(API + "/tags/rename", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ old: oldName, new: newName }),
        });
        let data = {};
        try { data = await resp.json(); } catch (e) {}
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        let text = "已重命名标签：" + data.old + " → " + data.new +
            "（影响 " + (data.affected || 0) + " 篇）";
        if (data.limited) text += "，超限跳过 " + data.limited + " 篇";
        setTagManageMsg(text, false);
        if (data.affected && ACTIVE_TAG &&
            ACTIVE_TAG.toLowerCase() === oldName.toLowerCase()) {
            ACTIVE_TAG = newName;
        }
        if (tagOldInput) tagOldInput.value = "";
        if (tagNewInput) tagNewInput.value = "";
        await load();
    } catch (error) {
        setTagManageMsg("重命名失败：" + error.message, true);
    }
}


async function deleteTag() {
    const name = (tagDeleteInput ? tagDeleteInput.value : "").trim();
    if (!name) {
        setTagManageMsg("请输入要删除的标签", true);
        return;
    }
    if (!confirm("从所有文档移除标签「" + name + "」？")) return;
    try {
        const resp = await fetch(API + "/tags/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ tag: name }),
        });
        let data = {};
        try { data = await resp.json(); } catch (e) {}
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        setTagManageMsg("已删除标签：" + data.tag + "（影响 " +
            (data.affected || 0) + " 篇）", false);
        if (ACTIVE_TAG && ACTIVE_TAG.toLowerCase() === name.toLowerCase()) {
            ACTIVE_TAG = "";
        }
        if (tagDeleteInput) tagDeleteInput.value = "";
        await load();
    } catch (error) {
        setTagManageMsg("删除失败：" + error.message, true);
    }
}


if (tagManageToggle && tagManagePanel) {
    tagManageToggle.addEventListener("click", function () {
        const show = tagManagePanel.style.display === "none";
        tagManagePanel.style.display = show ? "flex" : "none";
        if (show && ACTIVE_TAG) {
            if (tagOldInput) tagOldInput.value = ACTIVE_TAG;
            if (tagDeleteInput) tagDeleteInput.value = ACTIVE_TAG;
        }
    });
}
const tagRenameBtn = document.getElementById("tag-rename-btn");
if (tagRenameBtn) tagRenameBtn.addEventListener("click", renameTag);
const tagDeleteBtn = document.getElementById("tag-delete-btn");
if (tagDeleteBtn) tagDeleteBtn.addEventListener("click", deleteTag);


// ---------------------------------------------------------------- 加载

async function load(append, skipOpen) {
    if (!append) {
        listEl.innerHTML = '<div class="empty">加载中…</div>';
    }
    const seq = ++LOAD_SEQ;
    try {
        if (!append) {
            await loadSpaces();
            if (seq !== LOAD_SEQ) return;
            renderSpaceFilter();
        }
        const offset = append ? DOCS.length : 0;
        const response = await fetch(API + "/documents" + documentsQuery(offset));
        if (!response.ok) throw new Error("HTTP " + response.status);
        const data = await response.json();
        if (seq !== LOAD_SEQ) return;
        const pageDocs = data.documents || [];
        TOTAL_DOCS = Number(data.total != null ? data.total : (offset + pageDocs.length));
        DOCS = append ? DOCS.concat(pageDocs) : pageDocs;
        await loadTags();
        if (seq !== LOAD_SEQ) return;
        renderSourceOptions();
        renderList();
        if (!append && !skipOpen && !INITIAL_DOC_OPENED) {
            INITIAL_DOC_OPENED = true;
            await openDocumentFromQuery();
        }
    } catch (error) {
        if (seq !== LOAD_SEQ) return;
        listEl.innerHTML = '<div class="empty">加载失败：' + MKAI_HTML.escapeHtml(error.message) +
            "<br>确认后端已启动（uvicorn backend.main:app --reload）</div>";
    }
}

qEl.addEventListener("input", function () {
    clearTimeout(SEARCH_TIMER);
    SEARCH_TIMER = setTimeout(function () { load(); }, 300);
});
qEl.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
        event.preventDefault();
        clearTimeout(SEARCH_TIMER);
        load();
    }
});
if (loadMoreBtn) {
    loadMoreBtn.addEventListener("click", function () { load(true); });
}
document.getElementById("reload").addEventListener("click", function () {
    load();
    loadStats();
});
const statusFilterEl = document.getElementById("status-filter");
if (statusFilterEl) {
    statusFilterEl.addEventListener("change", function () {
        ACTIVE_STATUS = statusFilterEl.value || "";
        load();
    });
}
const spaceFilterEl = document.getElementById("space-filter");
if (spaceFilterEl) {
    spaceFilterEl.addEventListener("change", function () {
        ACTIVE_SPACE = spaceFilterEl.value === "" ? null : Number(spaceFilterEl.value);
        renderSpaceFilter();
        load();
    });
}
const spaceCreateBtn = document.getElementById("space-create");
if (spaceCreateBtn) spaceCreateBtn.addEventListener("click", createSpace);
const spaceRenameBtn = document.getElementById("space-rename");
if (spaceRenameBtn) spaceRenameBtn.addEventListener("click", renameActiveSpace);
const spaceNameInput = document.getElementById("space-name");
if (spaceNameInput) {
    spaceNameInput.addEventListener("keydown", function (event) {
        if (event.key === "Enter") { event.preventDefault(); createSpace(); }
    });
}
const spaceDeleteBtn = document.getElementById("space-delete");
if (spaceDeleteBtn) spaceDeleteBtn.addEventListener("click", deleteActiveSpace);
const spaceUpBtn = document.getElementById("space-up");
if (spaceUpBtn) spaceUpBtn.addEventListener("click", function () { moveActiveSpace(-1); });
const spaceDownBtn = document.getElementById("space-down");
if (spaceDownBtn) spaceDownBtn.addEventListener("click", function () { moveActiveSpace(1); });
const spaceArchiveBtn = document.getElementById("space-archive");
if (spaceArchiveBtn) spaceArchiveBtn.addEventListener("click", toggleArchiveActiveSpace);
const spaceShowArchivedEl = document.getElementById("space-show-archived");
if (spaceShowArchivedEl) {
    spaceShowArchivedEl.addEventListener("change", function () {
        SHOW_ARCHIVED = spaceShowArchivedEl.checked;
        const current = activeSpaceRecord();
        if (current && current.archived && !SHOW_ARCHIVED) {
            ACTIVE_SPACE = null;
            renderSpaceFilter();
            load();
            return;
        }
        renderSpaceFilter();
    });
}


// ---------------------------------------------------------------- 上传 / 视频 / 语义搜索

const actionMsg = document.getElementById("action-msg");


const uploadInput = document.getElementById("upload-file");
const importInput = document.getElementById("import-json");
let uploadBusy = false;
let importBusy = false;

function formatUploadSummary(summary) {
    if (window.MKAI_UPLOAD && typeof window.MKAI_UPLOAD.formatUploadSummary === "function") {
        return window.MKAI_UPLOAD.formatUploadSummary(summary);
    }
    return "上传完成";
}

async function postUploadFile(file) {
    const form = new FormData();
    form.append("file", file);
    const response = await fetch(API + "/documents/upload", {
        method: "POST",
        body: form
    });
    let data = {};
    try { data = await response.json(); } catch (e) {}
    if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
    return data;
}

async function uploadFiles(fileList) {
    if (uploadBusy) return;
    const files = Array.from(fileList || []);
    if (!files.length) return;
    uploadBusy = true;
    const uploadLabel = uploadInput ? uploadInput.closest("label") : null;
    if (uploadInput) uploadInput.disabled = true;
    if (uploadLabel) {
        uploadLabel.style.opacity = "0.6";
        uploadLabel.style.pointerEvents = "none";
    }
    const summary = { total: files.length, success: [], duplicate: [], failed: [] };
    try {
        for (let i = 0; i < files.length; i++) {
            const file = files[i];
            actionMsg.className = "msg";
            actionMsg.textContent = "上传中（" + (i + 1) + "/" + files.length + "）：" + file.name + " …";
            try {
                const data = await postUploadFile(file);
                if (data.duplicate) {
                    summary.duplicate.push({ name: file.name, title: data.title || data.filename || "" });
                } else if (data.skipped) {
                    summary.duplicate.push({ name: file.name, title: data.title || file.name });
                } else {
                    summary.success.push({
                        id: data.document_id,
                        name: data.filename || file.name,
                        chunks: data.total_chunks || 0,
                    });
                }
            } catch (error) {
                summary.failed.push({ name: file.name, error: error.message });
            }
        }
        if (summary.success.length) {
            load();
            loadStats();
        }
        if (files.length === 1 && summary.success.length === 1) {
            const ok = summary.success[0];
            // 笔记 + 主线判定在后台生成 → 单文件保持原有的轮询提示
            actionMsg.textContent =
                "已上传：" + ok.name + " → " + ok.chunks + " 个片段 · 分析中…";
            pollEnrich(ok.id, ok.name);
            return;
        }
        actionMsg.textContent = formatUploadSummary(summary);
    } finally {
        uploadBusy = false;
        if (uploadInput) uploadInput.disabled = false;
        if (uploadLabel) {
            uploadLabel.style.opacity = "";
            uploadLabel.style.pointerEvents = "";
        }
    }
}


// 轮询后台分析（笔记 + 主线判定），完成后刷新列表并给出结论
async function pollEnrich(documentId, label) {
    const deadline = Date.now() + 120000;
    while (Date.now() < deadline) {
        await new Promise(r => setTimeout(r, 3000));
        let s = {};
        try {
            s = await (await fetch(API + "/documents/" + documentId + "/enrich")).json();
        } catch (e) { continue; }
        if (s.state === "done") {
            // 重新拉文档列表，拿最新 status/recommend/note
            let doc = null;
            try {
                const list = await (await fetch(API + "/documents")).json();
                doc = (list.documents || []).find(d => d.id === documentId) || null;
            } catch (e) {}
            if (doc) {
                const verdictLabel = doc.status === "active" ? "匹配主线"
                    : (doc.status === "skipped" ? "已跳过" : "待分类");
                actionMsg.textContent = "已上传：" + (label || doc.title) +
                    " → " + doc.chunk_count + " 个片段 · " + verdictLabel;
                if (doc.recommend) actionMsg.textContent += " · " + doc.recommend;
            }
            load();
            loadStats();
            return;
        }
        if (s.state === "error") {
            actionMsg.textContent = "分析失败：" + (s.error || "未知错误") + "（已入库，可稍后重试）";
            load();
            return;
        }
    }
    actionMsg.textContent = "分析还在进行中（已入库可正常检索），稍后刷新列表看结果";
}


if (uploadInput) {
    uploadInput.addEventListener("change", function (event) {
        const files = event.target.files ? Array.from(event.target.files) : [];
        event.target.value = "";   // 允许重复上传同一个文件
        if (files.length) uploadFiles(files);
    });
}


// 拖拽上传交给 Dropzone 6（成熟库）：Dropzone 只负责拖拽/文件校验，
// 实际上传仍复用现有 uploadFiles（保留批量汇总、重复/失败统计）。
(function initUploadDropzone() {
    if (!window.Dropzone) return;
    window.Dropzone.autoDiscover = false;
    const el = document.getElementById("upload-dropzone");
    if (!el || el.dropzone) return;
    new window.Dropzone(el, {
        url: API + "/documents/upload",
        autoProcessQueue: false,
        acceptedFiles: ".txt,.md,.pdf,.docx,.srt,.vtt,.html,.htm",
        uploadMultiple: false,
        parallelUploads: 1,
        addRemoveLinks: false,
        dictDefaultMessage: "把文件拖到这里，或点此选择（可多选，.txt/.md/.pdf/.docx/.srt/.vtt/.html/.htm）",
        init: function () {
            this.on("addedfiles", function (files) {
                const picked = Array.from(files || []);
                this.removeAllFiles(true);
                if (picked.length) uploadFiles(picked);
            });
            this.on("error", function (file, message) {
                if (typeof message === "string") {
                    actionMsg.textContent = "不能上传：" + (file.name || "") + "（" + message + "）";
                }
            });
        }
    });
})();


async function importJsonFile(file) {
    if (importBusy) return;
    importBusy = true;
    const label = importInput ? importInput.closest("label") : null;
    if (importInput) importInput.disabled = true;
    if (label) {
        label.style.opacity = "0.6";
        label.style.pointerEvents = "none";
    }
    actionMsg.className = "msg";
    actionMsg.textContent = "导入中：" + file.name + " …";
    try {
        let payload;
        try {
            payload = JSON.parse(await file.text());
        } catch (e) {
            throw new Error("不是有效的 JSON 文件");
        }
        const response = await fetch(API + "/documents/import", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        let data = {};
        try { data = await response.json(); } catch (e) {}
        if (!response.ok) throw new Error(data.detail || ("HTTP " + response.status));
        actionMsg.textContent = "导入完成：新增 " + (data.imported || 0) +
            " 篇 · 跳过重复 " + (data.skipped || 0) +
            " 篇 · 失败 " + (data.failed || 0) + " 篇";
        if (data.imported) {
            load();
            loadStats();
        }
    } catch (error) {
        actionMsg.textContent = "导入失败：" + error.message;
    } finally {
        importBusy = false;
        if (importInput) importInput.disabled = false;
        if (label) {
            label.style.opacity = "";
            label.style.pointerEvents = "";
        }
    }
}


if (importInput) {
    importInput.addEventListener("change", function (event) {
        const file = event.target.files && event.target.files[0];
        event.target.value = "";
        if (file) importJsonFile(file);
    });
}


const pageFallback = document.getElementById("page-fallback");

function showPageFallback(show) {
    if (pageFallback) pageFallback.style.display = show ? "" : "none";
}

async function requestWebPage(body, pendingLabel) {
    actionMsg.textContent = pendingLabel;
    actionMsg.className = "msg";
    try {
        const response = await fetch(API + "/documents/from-url", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
        });
        const data = await response.json();
        if (!response.ok) {
            const error = new Error(data.detail || "HTTP " + response.status);
            error.detail = data.detail || "";
            throw error;
        }

        if (data.duplicate) {
            actionMsg.textContent = "重复内容，已跳过（" + (data.title || "") + "）";
            showPageFallback(false);
            load();
            loadStats();
            return true;
        }
        actionMsg.textContent = "已收录网页：" + data.title + "（" + data.total_chunks + " 个片段）· 分析中…";
        showPageFallback(false);
        document.getElementById("page-url").value = "";
        document.getElementById("page-title").value = "";
        document.getElementById("page-text").value = "";
        load();
        loadStats();
        pollEnrich(data.document_id, data.title);
        return true;
    } catch (error) {
        actionMsg.textContent = "收录失败：" + error.message;
        // 正文抓取失败（反爬/需 JS 渲染）→ 展示手动粘贴正文兜底
        const detail = error.detail || "";
        if (detail.indexOf("抓取失败") !== -1 || detail.indexOf("没有抓到") !== -1) {
            showPageFallback(true);
        }
        return false;
    }
}

async function addWebPage() {
    const url = document.getElementById("page-url").value.trim();
    if (!url) { alert("请输入网页 URL"); return; }

    const btn = document.getElementById("page-btn");
    btn.disabled = true;
    await requestWebPage({ url: url }, "抓取网页正文中（可能需要几秒）…");
    btn.disabled = false;
}

async function addWebPageManual() {
    const url = document.getElementById("page-url").value.trim();
    const title = document.getElementById("page-title").value.trim();
    const text = document.getElementById("page-text").value.trim();
    if (!url) { alert("请先在上方输入网页 URL"); return; }
    if (!text) { alert("请粘贴网页正文"); return; }

    const btn = document.getElementById("page-fallback-btn");
    btn.disabled = true;
    await requestWebPage({ url: url, title: title, text: text }, "正在用粘贴的正文收录…");
    btn.disabled = false;
}


document.getElementById("page-btn").addEventListener("click", addWebPage);
document.getElementById("page-fallback-btn").addEventListener("click", addWebPageManual);
document.getElementById("page-fallback-cancel").addEventListener("click", function () {
    showPageFallback(false);
});


async function addVideo() {
    const input = document.getElementById("video-url");
    const url = input.value.trim();
    if (!url) { alert("请输入视频 URL"); return; }

    const btn = document.getElementById("video-btn");
    btn.disabled = true;
    actionMsg.textContent = "抓取视频字幕中（yt-dlp，可能要几十秒）…";
    actionMsg.className = "msg";

    try {
        const response = await fetch(API + "/videos/ingest", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: url })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);

        actionMsg.textContent = "已添加视频：" + data.title + "（" + data.total_chunks + " 个片段）· 分析中…";
        input.value = "";
        load();
        loadStats();
        pollEnrich(data.document_id, data.title);
    } catch (error) {
        actionMsg.textContent = "添加失败：" + error.message;
    } finally {
        btn.disabled = false;
    }
}


document.getElementById("video-btn").addEventListener("click", addVideo);


async function semanticSearch() {
    const q = document.getElementById("semantic-q").value.trim();
    const box = document.getElementById("semantic-result");
    if (!q) { alert("请输入搜索内容"); return; }

    const filters = {
        query: q,
        top_k: Number((document.getElementById("recall-topk") || {}).value) || 5,
        tag: (document.getElementById("semantic-tag") || {}).value || "",
        source: (document.getElementById("semantic-source") || {}).value || "",
        date_from: (document.getElementById("semantic-from") || {}).value || "",
        date_to: (document.getElementById("semantic-to") || {}).value || "",
        space_id: ACTIVE_SPACE === null ? "" : String(ACTIVE_SPACE),
    };
    const helper = window.MKAI_SEARCH_FILTERS;
    if (helper) {
        const dateError = helper.validateDateRange(filters);
        if (dateError) {
            box.innerHTML = '<div class="msg">' + MKAI_HTML.escapeHtml(dateError) + "</div>";
            return;
        }
    }
    const params = helper
        ? helper.buildSearchParams(filters)
        : "query=" + encodeURIComponent(q) + "&top_k=5";

    box.innerHTML = '<div class="msg">召回测试中（混合检索 + 重排）…</div>';
    try {
        const response = await fetch(API + "/search?" + params);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);

        box.innerHTML = "";
        if (helper && helper.hasActiveFilters(filters)) {
            const active = helper.normalizeFilters(filters);
            const labels = [];
            if (active.tag) labels.push("标签：" + active.tag);
            if (active.source) labels.push("来源：" + active.source);
            if (active.space_id !== undefined && active.space_id !== "") {
                labels.push("空间：" + spaceName(Number(active.space_id)));
            }
            if (active.date_from) labels.push("从 " + active.date_from);
            if (active.date_to) labels.push("到 " + active.date_to);
            const note = document.createElement("div");
            note.className = "msg";
            note.textContent = "筛选条件：" + labels.join(" · ");
            box.appendChild(note);
        }
        (data.results || []).forEach(function (item, index) {
            const div = document.createElement("div");
            div.className = "search-result-item";
            const doc = DOCS.find(function (candidate) {
                return Number(candidate.id) === Number(item.document_id);
            });
            const head = document.createElement("div");
            head.className = "search-result-head";
            const docTitle = document.createElement("strong");
            docTitle.textContent = doc
                ? (doc.title || doc.filename || "（无标题）")
                : (item.title || "文档 #" + (item.document_id || "未知"));
            head.appendChild(docTitle);
            if (doc) {
                const openBtn = document.createElement("button");
                openBtn.type = "button";
                openBtn.className = "open-document-btn";
                openBtn.textContent = "查看文档";
                openBtn.addEventListener("click", function () {
                    openDocumentFromSearch(doc.id);
                });
                head.appendChild(openBtn);
            }
            div.appendChild(head);

            if (doc) {
                const meta = document.createElement("div");
                meta.className = "search-result-meta";
                const date = doc.published_at
                    ? "发布 " + formatTime(doc.published_at)
                    : (doc.created_at ? "收录 " + formatTime(doc.created_at) : "");
                meta.textContent = [hostOf(doc.source_url), date].filter(Boolean).join(" · ");
                div.appendChild(meta);
            }

            const score = document.createElement("div");
            score.className = "score";
            score.textContent = "第 " + (index + 1) + " 条匹配片段"
                + (typeof item.score === "number" ? " · 分数 " + item.score.toFixed(4) : "");
            div.appendChild(score);
            const text = document.createElement("div");
            text.textContent = item.content;
            div.appendChild(text);
            box.appendChild(div);
        });
        if (!data.results || !data.results.length) {
            const empty = document.createElement("div");
            empty.className = "msg";
            empty.textContent = "没搜到相关内容";
            box.appendChild(empty);
        }
    } catch (error) {
        box.innerHTML = '<div class="msg">召回测试失败：' + MKAI_HTML.escapeHtml(error.message) + "</div>";
    }
}


// SurfSense「source scope」式问答：勾选文档 → document_ids 只问这些；不选 → 当前知识空间/全库
function kbAskScopeText() {
    if (SELECTED.size) return "范围：已勾选的 " + SELECTED.size + " 篇文档";
    if (ACTIVE_SPACE !== null) return "范围：知识空间「" + spaceName(ACTIVE_SPACE) + "」";
    return "范围：全部知识库";
}

function renderAnswerWithCitations(container, text, citations) {
    container.textContent = "";
    const map = new Map();
    (citations || []).forEach(function (c) { if (c && c.n) map.set(Number(c.n), c); });
    const parts = String(text || "").split(/(\[\d+\])/g);
    parts.forEach(function (part) {
        const m = /^\[(\d+)\]$/.exec(part);
        const n = m ? Number(m[1]) : 0;
        if (m && map.has(n)) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "citation-ref";
            btn.textContent = "[" + n + "]";
            btn.title = map.get(n).title || "";
            btn.addEventListener("click", function () {
                const target = document.getElementById("kb-ask-source-" + n);
                if (!target) return;
                target.scrollIntoView({ block: "center" });
                target.classList.add("citation-target");
                setTimeout(function () { target.classList.remove("citation-target"); }, 1600);
            });
            container.appendChild(btn);
        } else {
            container.appendChild(document.createTextNode(part));
        }
    });
}

async function askKnowledgeBase() {
    const input = document.getElementById("kb-ask-input");
    const box = document.getElementById("kb-ask-result");
    const scope = document.getElementById("kb-ask-scope");
    const btn = document.getElementById("kb-ask-btn");
    const question = (input.value || "").trim();
    if (!question) { alert("请输入问题"); return; }
    const payload = {
        question: question,
        top_k: 3,
        think: false,
        published_within_hours: 0,
    };
    if (SELECTED.size) payload.document_ids = [...SELECTED].map(Number).filter(Number.isFinite);
    else if (ACTIVE_SPACE !== null) payload.space_id = ACTIVE_SPACE;
    if (scope) scope.textContent = kbAskScopeText();
    btn.disabled = true;
    box.textContent = "思考中…";
    try {
        const resp = await fetch(API + "/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        box.textContent = "";
        const answer = document.createElement("div");
        answer.className = "search-result-item";
        renderAnswerWithCitations(answer, data.answer || "（没有回答）", data.citations || []);
        box.appendChild(answer);
        const sources = data.sources || [];
        if (sources.length) {
            const title = document.createElement("div");
            title.className = "msg";
            title.style.fontWeight = "600";
            title.textContent = "引用来源（" + sources.length + "）";
            box.appendChild(title);
        }
        sources.forEach(function (item, index) {
            const row = document.createElement("div");
            row.className = "search-result-item";
            row.id = "kb-ask-source-" + (index + 1);
            const head = document.createElement("div");
            head.className = "search-result-head";
            const label = document.createElement("strong");
            label.textContent = "来源 " + (index + 1) + " · " + (item.title || ("文档 #" + (item.document_id || "?")));
            head.appendChild(label);
            if (item.document_id) {
                const open = document.createElement("button");
                open.type = "button";
                open.className = "open-document-btn";
                open.textContent = "查看文档";
                open.addEventListener("click", function () { openDocumentFromSearch(item.document_id); });
                head.appendChild(open);
            }
            row.appendChild(head);
            const text = document.createElement("div");
            text.textContent = item.content || "";
            row.appendChild(text);
            box.appendChild(row);
        });
    } catch (error) {
        box.textContent = "提问失败：" + error.message;
    } finally {
        btn.disabled = false;
    }
}

const kbAskBtn = document.getElementById("kb-ask-btn");
if (kbAskBtn) kbAskBtn.addEventListener("click", askKnowledgeBase);
const kbAskInput = document.getElementById("kb-ask-input");
if (kbAskInput) kbAskInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter") { event.preventDefault(); askKnowledgeBase(); }
});
const kbAskPanel = document.getElementById("kb-ask-panel");
if (kbAskPanel) kbAskPanel.addEventListener("toggle", function () {
    const scope = document.getElementById("kb-ask-scope");
    if (scope) scope.textContent = kbAskScopeText();
});


async function openDocumentFromSearch(documentId) {
    // 清除列表筛选，避免搜索结果对应的文档卡片被隐藏。
    const hadFilters = Boolean(
        qEl.value.trim() || ACTIVE_TAG || ACTIVE_STATUS || ACTIVE_SPACE !== null
    );
    qEl.value = "";
    ACTIVE_TAG = "";
    ACTIVE_STATUS = "";
    if (statusFilterEl) statusFilterEl.value = "";
    if (hadFilters) {
        ACTIVE_SPACE = null;
        renderSpaceFilter();
        await load(false, true);
    }
    let inDocs = DOCS.some(function (item) {
        return Number(item.id) === Number(documentId);
    });
    if (!inDocs) {
        // 目标文档可能在后面的分页里：直接按 id 拉详情补一张卡片
        try {
            const resp = await fetch(API + "/documents/" + documentId);
            if (resp.ok) {
                const data = await resp.json();
                const note = data.note || {};
                DOCS.unshift({
                    id: data.id,
                    title: data.title || data.filename,
                    source_url: data.source_url,
                    created_at: data.created_at,
                    published_at: data.published_at,
                    chunk_count: data.chunk_count != null ? data.chunk_count : 0,
                    tldr: note.tldr || "",
                    tags: note.tags || [],
                    has_note: Boolean(data.note),
                    status: data.status || "active",
                    recommend: data.recommend || "",
                    difficulty: note.difficulty || "",
                    domain: note.domain || "",
                    enrich: data.enrich || "done",
                    enrich_error: data.enrich_error || "",
                    space_id: data.space_id || 0,
                });
            }
        } catch (error) {}
    }
    renderTagFilter();
    renderList();
    const card = Array.from(listEl.querySelectorAll(".card")).find(function (item) {
        return Number(item.dataset.documentId) === Number(documentId);
    });
    if (!card) return false;
    if (!card.querySelector(".detail")) {
        const doc = DOCS.find(function (item) { return Number(item.id) === Number(documentId); });
        if (doc) await toggleDetail(doc, card);
    }
    card.scrollIntoView({ behavior: "smooth", block: "start" });
    return true;
}

async function openDocumentFromQuery() {
    const links = window.MKAISourceLinks;
    const documentId = links
        ? links.documentIdFromSearch(window.location.search)
        : null;
    if (!documentId) return false;
    const opened = await openDocumentFromSearch(documentId);
    if (!opened) {
        const notice = document.getElementById("action-msg");
        if (notice) notice.textContent = "没有找到来源文档 #" + documentId + "，它可能已被删除。";
    }
    return opened;
}


document.getElementById("semantic-btn").addEventListener("click", semanticSearch);
const semanticClearBtn = document.getElementById("semantic-clear");
if (semanticClearBtn) {
    semanticClearBtn.addEventListener("click", function () {
        ["semantic-tag", "semantic-source", "semantic-from", "semantic-to"].forEach(function (id) {
            const input = document.getElementById(id);
            if (input) input.value = "";
        });
        document.querySelectorAll(".preset-btn").forEach(function (btn) {
            btn.classList.remove("active");
        });
    });
}
document.querySelectorAll(".preset-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
        const helper = window.MKAI_SEARCH_FILTERS;
        if (!helper) return;
        const range = helper.dateRangePreset(Number(btn.getAttribute("data-days") || 0));
        const fromInput = document.getElementById("semantic-from");
        const toInput = document.getElementById("semantic-to");
        if (fromInput) fromInput.value = range.date_from;
        if (toInput) toInput.value = range.date_to;
        document.querySelectorAll(".preset-btn").forEach(function (other) {
            other.classList.remove("active");
        });
        btn.classList.add("active");
    });
});
document.getElementById("semantic-q").addEventListener("keydown", function (event) {
    if (event.key === "Enter") { event.preventDefault(); semanticSearch(); }
});

// ---------------------------------------------------------------- 学习讲解

async function learnTopic() {
    const topicEl = document.getElementById("learn-topic");
    const levelEl = document.getElementById("learn-level");
    const box = document.getElementById("learn-result");
    const topic = topicEl.value.trim();
    if (!topic) { alert("请输入想学的主题"); return; }
    const btn = document.getElementById("learn-btn");
    btn.disabled = true;
    box.innerHTML = '<div class="msg">正在生成学习讲解与自测题（可能要十几秒）…</div>';
    try {
        const response = await fetch(API + "/learn", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ topic: topic, level: levelEl.value, top_k: 3 }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        renderLesson(box, data);
    } catch (error) {
        box.innerHTML = "";
        const msg = document.createElement("div");
        msg.className = "msg err";
        msg.textContent = "生成失败：" + error.message;
        box.appendChild(msg);
    } finally {
        btn.disabled = false;
    }
}

function renderLesson(box, data) {
    box.innerHTML = "";
    const wrap = document.createElement("div");
    wrap.className = "note-block";

    if (data.error) {
        const err = document.createElement("p");
        err.className = "msg err";
        err.textContent = data.error;
        wrap.appendChild(err);
    }

    const heading = document.createElement("h3");
    heading.textContent = "学习讲解 · " + (data.topic || "");
    wrap.appendChild(heading);

    const text = document.createElement("div");
    text.className = "lecture";
    text.style.whiteSpace = "pre-wrap";
    text.textContent = data.explanation || "";
    wrap.appendChild(text);

    if (data.key_points && data.key_points.length) {
        const h = document.createElement("h3");
        h.textContent = "关键要点";
        wrap.appendChild(h);
        const ul = document.createElement("ul");
        data.key_points.forEach(function (point) {
            const li = document.createElement("li");
            li.textContent = point;
            ul.appendChild(li);
        });
        wrap.appendChild(ul);
    }

    const quiz = data.quiz || [];
    if (quiz.length) {
        const h = document.createElement("h3");
        h.textContent = "自测题（" + quiz.length + " 题）";
        wrap.appendChild(h);
        quiz.forEach(function (q, qi) {
            const qbox = document.createElement("div");
            qbox.className = "note-block";
            const qt = document.createElement("p");
            qt.style.fontWeight = "600";
            qt.textContent = (qi + 1) + ". " + q.question;
            qbox.appendChild(qt);
            const feedback = document.createElement("div");
            feedback.className = "msg";
            q.options.forEach(function (opt, oi) {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "note-edit-btn";
                btn.style.display = "block";
                btn.style.marginTop = "4px";
                btn.textContent = String.fromCharCode(65 + oi) + ". " + opt;
                btn.addEventListener("click", function () {
                    qbox.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
                    const right = oi === q.answer_index;
                    feedback.textContent = (right ? "回答正确。 " : "回答错误。 ") + (q.explanation || "");
                    feedback.className = "msg" + (right ? " ok" : " err");
                    recordAttempt(data.topic, data.level, q, oi, right);
                });
                qbox.appendChild(btn);
            });
            qbox.appendChild(feedback);
            wrap.appendChild(qbox);
        });
    }

    if (data.sources && data.sources.length) {
        const h = document.createElement("h3");
        h.textContent = "参考资料";
        wrap.appendChild(h);
        const links = window.MKAISourceLinks;
        data.sources.forEach(function (s, i) {
            const line = document.createElement("div");
            line.className = "msg";
            line.textContent = "[" + (i + 1) + "] " + (s.title || "（无标题）");
            const url = links ? links.documentUrl(s.document_id) : null;
            if (url) {
                const a = document.createElement("a");
                a.href = url;
                a.textContent = " 查看原文档";
                line.appendChild(a);
            }
            wrap.appendChild(line);
        });
    }
    box.appendChild(wrap);
}

async function recordAttempt(topic, level, question, selectedIndex, correct) {
    try {
        await fetch(API + "/learn/attempts", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                topic: topic || "", level: level || "beginner",
                question: question.question, selected_index: selectedIndex,
                answer_index: question.answer_index,
            }),
        });
        loadLearningHistory();
    } catch (e) { /* 记录失败不影响答题反馈 */ }
}

async function loadLearningHistory() {
    const box = document.getElementById("learn-history");
    if (!box) return;
    try {
        const response = await fetch(API + "/learn/attempts?limit=10");
        if (!response.ok) return;
        const data = await response.json();
        box.innerHTML = "";
        const m = data.mastery || {};
        if (!m.total) return;
        const summary = document.createElement("div");
        summary.className = "msg";
        summary.textContent = "学习记录：已答 " + m.total + " 题 · 正确率 "
            + Math.round((m.accuracy || 0) * 100) + "%";
        box.appendChild(summary);
        Object.keys(m.by_topic || {}).forEach(function (topic) {
            const t = m.by_topic[topic];
            const line = document.createElement("div");
            line.className = "msg";
            line.textContent = "  " + topic + "：" + t.correct + "/" + t.total
                + "（" + Math.round((t.accuracy || 0) * 100) + "%）";
            box.appendChild(line);
        });
    } catch (e) { /* 忽略 */ }
}

async function loadLearningReview() {
    const box = document.getElementById("learn-review");
    if (!box) return;
    try {
        const response = await fetch(API + "/learn/review");
        if (!response.ok) return;
        const data = await response.json();
        box.innerHTML = "";
        const items = data.items || [];
        if (!items.length) return;
        const title = document.createElement("div");
        title.className = "msg";
        title.style.fontWeight = "600";
        title.textContent = "复习建议（" + data.total_topics + " 个主题，"
            + data.need_review + " 个需重点复习）";
        box.appendChild(title);
        const priorityLabel = { review: "重点复习", practice: "多练几题",
                                consolidate: "巩固", mastered: "已掌握" };
        items.forEach(function (item) {
            const row = document.createElement("div");
            row.className = "msg";
            const text = document.createElement("span");
            text.textContent = "[" + (priorityLabel[item.priority] || item.priority) + "] "
                + item.topic + "：" + item.correct + "/" + item.total
                + "（" + Math.round((item.accuracy || 0) * 100) + "%）· "
                + item.action + " · 建议难度：" + item.suggested_level;
            row.appendChild(text);
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "note-edit-btn";
            btn.style.marginLeft = "8px";
            btn.textContent = "重新学习";
            btn.addEventListener("click", function () {
                const topicEl = document.getElementById("learn-topic");
                const levelEl = document.getElementById("learn-level");
                topicEl.value = item.topic;
                levelEl.value = item.suggested_level;
                learnTopic();
                box.scrollIntoView({ behavior: "smooth", block: "start" });
            });
            row.appendChild(btn);
            box.appendChild(row);
        });
    } catch (e) { /* 忽略 */ }
}

async function loadLearningReminders() {
    const box = document.getElementById("learn-reminders");
    if (!box) return;
    try {
        const response = await fetch(API + "/learn/reminders");
        if (!response.ok) return;
        const data = await response.json();
        box.innerHTML = "";
        const items = data.reminders || [];
        if (!items.length) return;
        const title = document.createElement("div");
        title.className = "msg";
        title.style.fontWeight = "600";
        title.textContent = "学习提醒（" + data.total + " 项："
            + data.review_count + " 个待复习 · " + data.plan_count + " 个计划未完成）";
        const notifyBtn = document.createElement("button");
        notifyBtn.type = "button";
        notifyBtn.className = "note-edit-btn";
        notifyBtn.style.marginLeft = "8px";
        notifyBtn.textContent = "发送到通知中心";
        notifyBtn.addEventListener("click", async function () {
            try {
                const resp = await fetch(API + "/learn/reminders/notify", { method: "POST" });
                const result = await resp.json();
                const msg = document.getElementById("action-msg");
                if (msg) {
                    msg.className = "msg";
                    msg.textContent = result.notified
                        ? "已发送学习提醒到通知中心"
                        : "今天已经发送过学习提醒了";
                }
                if (window.MKAI && window.MKAI.refreshNotificationBadge) {
                    window.MKAI.refreshNotificationBadge();
                }
            } catch (e) { /* 忽略 */ }
        });
        title.appendChild(notifyBtn);
        box.appendChild(title);

        const priorityLabel = { high: "优先", medium: "建议", low: "可选" };
        items.forEach(function (item) {
            const row = document.createElement("div");
            row.className = "msg";
            const text = document.createElement("span");
            const prefix = item.kind === "plan" ? "学习计划" : "复习";
            let line = "[" + (priorityLabel[item.priority] || item.priority)
                + " · " + prefix + "] ";
            if (item.kind === "plan") {
                line += (item.title || item.topic) + "：" + item.reason;
                if (item.next_step) line += " · 下一步：" + item.next_step;
            } else {
                line += item.topic + "：" + item.reason
                    + " · 建议难度：" + item.suggested_level;
            }
            text.textContent = line;
            row.appendChild(text);
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "note-edit-btn";
            btn.style.marginLeft = "8px";
            btn.textContent = item.kind === "plan" ? "查看计划" : "重新学习";
            btn.addEventListener("click", function () {
                if (item.kind === "plan") {
                    const history = document.getElementById("learn-plans-history");
                    if (history) history.scrollIntoView({ behavior: "smooth", block: "start" });
                } else {
                    const topicEl = document.getElementById("learn-topic");
                    const levelEl = document.getElementById("learn-level");
                    topicEl.value = item.topic;
                    levelEl.value = item.suggested_level || "beginner";
                    learnTopic();
                    const resultBox = document.getElementById("learn-result");
                    if (resultBox) resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
                }
            });
            row.appendChild(btn);
            box.appendChild(row);
        });
    } catch (e) { /* 忽略 */ }
}

document.getElementById("learn-btn").addEventListener("click", learnTopic);
const learnProjectBtn = document.getElementById("learn-project-btn");
if (learnProjectBtn) learnProjectBtn.addEventListener("click", learnProject);
const learnReportBtn = document.getElementById("learn-report-btn");
if (learnReportBtn) learnReportBtn.addEventListener("click", exportLearningReport);
document.getElementById("learn-topic").addEventListener("keydown", function (event) {
    if (event.key === "Enter") { event.preventDefault(); learnTopic(); }
});

async function learnPlan() {
    const topicEl = document.getElementById("learn-topic");
    const levelEl = document.getElementById("learn-level");
    const box = document.getElementById("learn-plan-result");
    const topic = topicEl.value.trim();
    if (!topic) { alert("请输入想学的主题"); return; }
    const btn = document.getElementById("learn-plan-btn");
    btn.disabled = true;
    box.innerHTML = '<div class="msg">正在生成学习计划（可能要十几秒）…</div>';
    try {
        const response = await fetch(API + "/learn/plan", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ topic: topic, level: levelEl.value, top_k: 3 }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        renderPlan(box, data);
    } catch (error) {
        box.innerHTML = "";
        const msg = document.createElement("div");
        msg.className = "msg err";
        msg.textContent = "生成失败：" + error.message;
        box.appendChild(msg);
    } finally {
        btn.disabled = false;
    }
}

function renderPlan(box, data) {
    box.innerHTML = "";
    const wrap = document.createElement("div");
    wrap.className = "note-block";
    if (data.error) {
        const err = document.createElement("p");
        err.className = "msg err";
        err.textContent = data.error;
        wrap.appendChild(err);
    }
    const h = document.createElement("h3");
    h.textContent = "学习计划 · " + (data.title || data.topic || "");
    wrap.appendChild(h);
    if (data.goal) {
        const goal = document.createElement("p");
        goal.textContent = "目标：" + data.goal;
        wrap.appendChild(goal);
    }
    if (data.id) {
        const done = (data.completed_steps || []).length;
        const total = (data.steps || []).length;
        const bar = document.createElement("div");
        bar.className = "msg plan-progress";
        bar.textContent = "进度：" + done + "/" + total
            + "（" + Math.round((data.progress || 0) * 100) + "%）";
        wrap.appendChild(bar);
    }
    (data.steps || []).forEach(function (step, i) {
        const row = document.createElement("div");
        row.className = "note-block";
        const t = document.createElement("p");
        t.style.fontWeight = "600";
        t.textContent = (i + 1) + ". " + step.title;
        row.appendChild(t);
        if (step.goal) {
            const g = document.createElement("div");
            g.className = "msg";
            g.textContent = "目标：" + step.goal;
            row.appendChild(g);
        }
        if (step.task) {
            const tk = document.createElement("div");
            tk.className = "msg";
            tk.textContent = "任务：" + step.task;
            row.appendChild(tk);
        }
        if (step.checkpoint) {
            const c = document.createElement("div");
            c.className = "msg";
            c.textContent = "检验：" + step.checkpoint;
            row.appendChild(c);
        }
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "note-edit-btn";
        btn.textContent = "学习这一步";
        btn.addEventListener("click", function () {
            document.getElementById("learn-topic").value = step.title || data.topic || "";
            document.getElementById("learn-level").value = data.level || "beginner";
            learnTopic();
        });
        row.appendChild(btn);
        const done = data.completed_steps || [];
        const mark = document.createElement("label");
        mark.style.marginLeft = "8px";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = done.indexOf(i) >= 0;
        cb.addEventListener("change", function () {
            const current = Array.from(document.querySelectorAll("#learn-plan-result .plan-step-done"))
                .filter(function (x) { return x.checked; })
                .map(function (x) { return Number(x.dataset.stepIndex); });
            savePlanProgress(data.id, current, box);
        });
        cb.className = "plan-step-done";
        cb.dataset.stepIndex = String(i);
        mark.appendChild(cb);
        mark.appendChild(document.createTextNode(" 已完成"));
        row.appendChild(mark);
        wrap.appendChild(row);
    });
    box.appendChild(wrap);
}

async function learnProject() {
    const topicEl = document.getElementById("learn-topic");
    const levelEl = document.getElementById("learn-level");
    const box = document.getElementById("learn-project-result");
    const topic = topicEl.value.trim();
    if (!topic) { alert("请输入想学的主题"); return; }
    const btn = document.getElementById("learn-project-btn");
    btn.disabled = true;
    box.innerHTML = '<div class="msg">正在生成项目实战任务（可能要十几秒）…</div>';
    try {
        const response = await fetch(API + "/learn/project", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ topic: topic, level: levelEl.value, top_k: 3 }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
        renderProject(box, data);
    } catch (error) {
        box.innerHTML = "";
        const msg = document.createElement("div");
        msg.className = "msg err";
        msg.textContent = "生成失败：" + error.message;
        box.appendChild(msg);
    } finally {
        btn.disabled = false;
    }
}

function renderProject(box, data) {
    box.innerHTML = "";
    const wrap = document.createElement("div");
    wrap.className = "note-block";
    if (data.error) {
        const err = document.createElement("p");
        err.className = "msg err";
        err.textContent = data.error;
        wrap.appendChild(err);
    }
    const h = document.createElement("h3");
    h.textContent = "项目实战 · " + (data.title || data.topic || "");
    wrap.appendChild(h);
    if (data.goal) {
        const goal = document.createElement("p");
        goal.textContent = "目标：" + data.goal;
        wrap.appendChild(goal);
    }
    if (data.scenario) {
        const scenario = document.createElement("div");
        scenario.className = "msg";
        scenario.textContent = "场景：" + data.scenario;
        wrap.appendChild(scenario);
    }
    if ((data.deliverables || []).length) {
        const title = document.createElement("div");
        title.className = "msg";
        title.style.fontWeight = "600";
        title.textContent = "交付物";
        wrap.appendChild(title);
        const list = document.createElement("ul");
        data.deliverables.forEach(function (item) {
            const li = document.createElement("li");
            li.className = "msg";
            li.textContent = item;
            list.appendChild(li);
        });
        wrap.appendChild(list);
    }
    (data.tasks || []).forEach(function (task, i) {
        const row = document.createElement("div");
        row.className = "note-block";
        const t = document.createElement("p");
        t.style.fontWeight = "600";
        t.textContent = (i + 1) + ". " + task.title;
        row.appendChild(t);
        if (task.detail) {
            const d = document.createElement("div");
            d.className = "msg";
            d.textContent = "要做：" + task.detail;
            row.appendChild(d);
        }
        if (task.acceptance) {
            const a = document.createElement("div");
            a.className = "msg";
            a.textContent = "验收：" + task.acceptance;
            row.appendChild(a);
        }
        wrap.appendChild(row);
    });
    if ((data.acceptance || []).length) {
        const title = document.createElement("div");
        title.className = "msg";
        title.style.fontWeight = "600";
        title.textContent = "整体验收标准";
        wrap.appendChild(title);
        const list = document.createElement("ul");
        data.acceptance.forEach(function (item) {
            const li = document.createElement("li");
            li.className = "msg";
            li.textContent = item;
            list.appendChild(li);
        });
        wrap.appendChild(list);
    }
    if ((data.sources || []).length) {
        const src = document.createElement("div");
        src.className = "msg";
        src.textContent = "参考来源：" + data.sources.map(function (s) {
            return s.title || ("文档 #" + (s.document_id || ""));
        }).join("、");
        wrap.appendChild(src);
    }
    box.appendChild(wrap);
}

async function exportLearningReport() {
    const box = document.getElementById("learn-report-result");
    const btn = document.getElementById("learn-report-btn");
    if (!box || !btn) return;
    btn.disabled = true;
    box.innerHTML = '<div class="msg">正在生成学习报告…</div>';
    try {
        const response = await fetch(API + "/learn/report?format=markdown");
        const text = await response.text();
        if (!response.ok) throw new Error(text || "HTTP " + response.status);
        box.innerHTML = "";
        const title = document.createElement("div");
        title.className = "msg";
        title.style.fontWeight = "600";
        title.textContent = "学习报告";
        const download = document.createElement("button");
        download.type = "button";
        download.className = "note-edit-btn";
        download.style.marginLeft = "8px";
        download.textContent = "下载 Markdown";
        download.addEventListener("click", function () {
            const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = "学习报告.md";
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
        });
        title.appendChild(download);
        box.appendChild(title);
        const pre = document.createElement("pre");
        pre.className = "msg";
        pre.style.whiteSpace = "pre-wrap";
        pre.style.overflowX = "auto";
        pre.textContent = text;
        box.appendChild(pre);
    } catch (error) {
        box.innerHTML = "";
        const msg = document.createElement("div");
        msg.className = "msg err";
        msg.textContent = "导出失败：" + error.message;
        box.appendChild(msg);
    } finally {
        btn.disabled = false;
    }
}

async function savePlanProgress(planId, completedSteps, box) {
    if (!planId) return;
    try {
        const response = await fetch(API + "/learn/plans/" + planId + "/progress", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ completed_steps: completedSteps }),
        });
        if (!response.ok) return;
        const plan = await response.json();
        const bar = box.querySelector(".plan-progress");
        if (bar) bar.textContent = "进度：" + (plan.completed_steps || []).length
            + "/" + (plan.steps || []).length + "（" + Math.round((plan.progress || 0) * 100) + "%）";
        loadPlanHistory();
    } catch (e) { /* 忽略 */ }
}

async function loadPlanHistory() {
    const box = document.getElementById("learn-plans-history");
    if (!box) return;
    try {
        const response = await fetch(API + "/learn/plans?limit=5");
        if (!response.ok) return;
        const data = await response.json();
        box.innerHTML = "";
        const plans = data.plans || [];
        if (!plans.length) return;
        const title = document.createElement("div");
        title.className = "msg";
        title.style.fontWeight = "600";
        title.textContent = "我的学习计划";
        box.appendChild(title);
        plans.forEach(function (plan) {
            const row = document.createElement("div");
            row.className = "msg";
            const text = document.createElement("span");
            text.textContent = "#" + plan.id + " " + (plan.title || plan.topic) + " · 进度 "
                + (plan.completed_steps || []).length + "/" + (plan.steps || []).length
                + "（" + Math.round((plan.progress || 0) * 100) + "%）";
            row.appendChild(text);
            const view = document.createElement("button");
            view.type = "button";
            view.className = "note-edit-btn";
            view.style.marginLeft = "8px";
            view.textContent = "查看";
            view.addEventListener("click", function () {
                renderPlan(document.getElementById("learn-plan-result"), plan);
            });
            row.appendChild(view);
            const del = document.createElement("button");
            del.type = "button";
            del.className = "note-edit-btn";
            del.style.marginLeft = "6px";
            del.textContent = "删除";
            del.addEventListener("click", async function () {
                if (!confirm("删除学习计划「" + (plan.title || plan.topic) + "」？")) return;
                await fetch(API + "/learn/plans/" + plan.id, { method: "DELETE" });
                loadPlanHistory();
            });
            row.appendChild(del);
            box.appendChild(row);
        });
    } catch (e) { /* 忽略 */ }
}

document.getElementById("learn-plan-btn").addEventListener("click", learnPlan);

// 难度策略提示：选择难度时展示会按什么深度讲解
let LEVEL_GUIDES = {};
async function loadLevelGuides() {
    try {
        const response = await fetch(API + "/learn/levels");
        if (!response.ok) return;
        const data = await response.json();
        (data.levels || []).forEach(function (g) { LEVEL_GUIDES[g.level] = g; });
        showLevelHint();
    } catch (e) { /* 忽略 */ }
}

function showLevelHint() {
    const el = document.getElementById("learn-level-hint");
    const levelEl = document.getElementById("learn-level");
    if (!el || !levelEl) return;
    const g = LEVEL_GUIDES[levelEl.value];
    el.textContent = g ? (g.label + "：" + g.focus + "（" + g.length + "）") : "";
}

document.getElementById("learn-level").addEventListener("change", showLevelHint);
loadLevelGuides();


// 导出链接指向后端（相对路径会指到前端 5500，所以用 JS 设绝对地址）
document.querySelectorAll(".mini-link").forEach(function (link) {
    const path = link.getAttribute("href");
    if (path && path.indexOf("/export") === 0) {
        link.href = API + path;
    }
});


// ---------------------------------------------------------------- 数据源 → 知识库（网页 URL / GitHub，定时同步）
const ghRepoInput = document.getElementById("gh-repo-input");
const ghWatchAdd = document.getElementById("gh-watch-add");
const ghWatchMsg = document.getElementById("gh-watch-msg");
const ghWatchList = document.getElementById("gh-watch-list");
const dsType = document.getElementById("ds-type");
const dsSpace = document.getElementById("ds-space");
const dsInterval = document.getElementById("ds-interval");
let WATCH_SPACES = [];

async function fillWatchSpaces() {
    if (!dsSpace) return;
    const prev = dsSpace.value || "0";
    try {
        const resp = await fetch(API + "/spaces");
        if (!resp.ok) return;
        const data = await resp.json();
        WATCH_SPACES = data.spaces || [];
        const active = WATCH_SPACES.filter(function (s) { return !s.archived; });
        dsSpace.innerHTML = "";
        const zero = document.createElement("option");
        zero.value = "0";
        zero.textContent = "知识空间：未分组";
        dsSpace.appendChild(zero);
        active.forEach(function (s) {
            const opt = document.createElement("option");
            opt.value = String(s.id);
            opt.textContent = s.name + " (" + (s.document_count || 0) + ")";
            dsSpace.appendChild(opt);
        });
        const keep = [...dsSpace.options].some(function (o) { return o.value === prev; });
        dsSpace.value = keep ? prev : "0";
    } catch (e) { /* 空间加载失败不影响数据源列表 */ }
}

function watchSpaceName(id) {
    const sid = Number(id || 0);
    if (!sid) return "未分组";
    const found = WATCH_SPACES.find(function (s) { return Number(s.id) === sid; });
    return found ? found.name : ("空间 #" + sid);
}

async function loadGhWatches() {
    if (!ghWatchList) return;
    await fillWatchSpaces();
    try {
        const resp = await fetch(API + "/watches");
        if (!resp.ok) return;
        const data = await resp.json();
        const items = data.watches || [];
        ghWatchList.innerHTML = "";
        if (!items.length) {
            const empty = document.createElement("div");
            empty.className = "msg";
            empty.textContent = "还没有数据源：选类型、填 URL 或 owner/repo，点「接入知识库」；首次同步后自动解析并可检索。";
            ghWatchList.appendChild(empty);
            return;
        }
        items.forEach(function (w) {
            const row = document.createElement("div");
            row.className = "msg";
            const typeLabel = w.source_type === "url" ? "网页"
                : (w.source_type === "github_repo" ? "GitHub" : (w.source_type || "数据源"));
            const last = w.last_run ? (" · 最近 " + (w.last_run.status || "")) : "";
            row.textContent = "[" + typeLabel + "] " + (w.title || w.source_ref)
                + " · 空间：" + watchSpaceName(w.space_id)
                + " · 每 " + w.interval_minutes + " 分钟"
                + (w.enabled ? "" : " · 已停止")
                + " · 上次 " + (w.last_synced_at || "—") + " · 下次 " + (w.next_sync_at || "—")
                + " · 失败 " + (w.fail_count || 0) + "/5" + last;
            if (w.last_run && w.last_run.message) row.title = w.last_run.message;
            const run = document.createElement("button");
            run.type = "button";
            run.textContent = "立即同步";
            run.addEventListener("click", async function () {
                run.disabled = true;
                run.textContent = "同步中…";
                try {
                    const r = await fetch(API + "/watches/" + w.id + "/run", { method: "POST" });
                    const d = await r.json().catch(function () { return {}; });
                    if (!r.ok) throw new Error(d.detail || ("HTTP " + r.status));
                    ghWatchMsg.textContent = "同步完成：" + ((d.result && d.result.message) || "ok");
                } catch (e) { ghWatchMsg.textContent = "同步失败：" + e.message; }
                loadGhWatches();
            });
            row.appendChild(run);
            const stop = document.createElement("button");
            stop.type = "button";
            stop.textContent = "移除数据源";
            stop.addEventListener("click", async function () {
                await fetch(API + "/watches/" + w.id, { method: "DELETE" });
                loadGhWatches();
            });
            row.appendChild(stop);
            ghWatchList.appendChild(row);
        });
    } catch (e) { /* 忽略 */ }
}

if (dsType && ghRepoInput) {
    dsType.addEventListener("change", function () {
        ghRepoInput.placeholder = dsType.value === "url"
            ? "网页 URL，如 https://example.com/article"
            : "owner/repo 或 https://github.com/owner/repo";
    });
}

if (ghWatchAdd) {
    ghWatchAdd.addEventListener("click", async function () {
        const kind = dsType ? dsType.value : "url";
        const value = (ghRepoInput.value || "").trim();
        if (!value) {
            ghWatchMsg.textContent = kind === "url" ? "请输入网页 URL" : "请输入 owner/repo";
            return;
        }
        const interval = Number(dsInterval ? dsInterval.value : 30) || 30;
        const spaceId = Number(dsSpace ? dsSpace.value : 0) || 0;
        ghWatchAdd.disabled = true;
        ghWatchMsg.textContent = "正在接入…";
        try {
            const isUrl = kind === "url";
            const resp = await fetch(API + (isUrl ? "/watches/url" : "/watches/github"), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(isUrl
                    ? { url: value, interval_minutes: interval, space_id: spaceId }
                    : { repo: value, interval_minutes: interval, space_id: spaceId }),
            });
            const data = await resp.json().catch(function () { return {}; });
            if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
            ghWatchMsg.textContent = "已接入 " + data.watch.source_ref + " → " + watchSpaceName(spaceId)
                + "，首轮同步已开始";
            ghRepoInput.value = "";
            await loadGhWatches();
            setTimeout(loadGhWatches, 3000);
        } catch (e) { ghWatchMsg.textContent = "接入失败：" + e.message; }
        ghWatchAdd.disabled = false;
    });
}


async function loadKbHealth() {
    const el = document.getElementById("kb-health");
    if (!el) return;
    try {
        const resp = await fetch(API + "/knowledge/health");
        if (!resp.ok) { el.textContent = ""; return; }
        const d = await resp.json();
        const pending = (d.by_enrich && (d.by_enrich.pending || 0)) + (d.by_enrich && (d.by_enrich.running || 0));
        const failed = (d.by_enrich && (d.by_enrich.error || 0)) || 0;
        const parts = [
            "文档 " + (d.documents || 0) + " 篇",
            "片段 " + (d.chunks || 0),
            "待分析 " + pending,
            "分析失败 " + failed,
            "缺向量 " + (d.missing_vectors || 0),
            "解析警告 " + (d.parse_warning_docs || 0),
            "更新监视 " + (d.watch_enabled || 0),
        ];
        el.textContent = "知识库健康：" + parts.join(" · ");
        const btn = document.getElementById("kb-health-reindex");
        if (btn) {
            btn.style.display = (d.missing_vectors || 0) > 0 ? "" : "none";
            btn.textContent = "补算缺向量（" + (d.missing_vectors || 0) + "）";
        }
        renderKbHealthIssues(d);
    } catch (e) { el.textContent = ""; }
}

function renderKbHealthIssues(d) {
    const detail = document.getElementById("kb-health-detail");
    const body = document.getElementById("kb-health-detail-body");
    const summary = document.getElementById("kb-health-detail-summary");
    if (!detail || !body || !summary) return;
    const warnings = d.warning_items || [];
    const failed = d.failed_items || [];
    const missing = d.missing_vector_items || [];
    if (!warnings.length && !failed.length && !missing.length) {
        detail.style.display = "none";
        return;
    }
    detail.style.display = "";
    summary.textContent = "查看健康度问题（解析警告 " + warnings.length + " · 分析失败 "
        + failed.length + " · 缺向量文档 " + missing.length + "）";
    body.textContent = "";
    function addSection(title, items, textFn) {
        if (!items.length) return;
        const h = document.createElement("div");
        h.style.fontWeight = "600";
        h.textContent = title;
        body.appendChild(h);
        items.forEach(function (item) {
            const row = document.createElement("div");
            row.className = "search-result-item";
            row.textContent = textFn(item);
            body.appendChild(row);
        });
    }
    addSection("解析警告", warnings, function (it) {
        return "#" + it.document_id + " " + it.title + "：" + (it.warnings || []).join("；");
    });
    addSection("分析失败", failed, function (it) {
        return "#" + it.document_id + " " + it.title + "：" + (it.error || "（无错误信息）");
    });
    addSection("缺向量文档", missing, function (it) {
        return "#" + it.document_id + " " + it.title + "（" + it.count + " 个片段缺向量）";
    });
}

const kbHealthReindex = document.getElementById("kb-health-reindex");
if (kbHealthReindex) kbHealthReindex.addEventListener("click", async function () {
    const msg = document.getElementById("kb-health-msg");
    kbHealthReindex.disabled = true;
    msg.textContent = "正在补算缺向量…";
    try {
        const resp = await fetch(API + "/db/reindex-vectors?limit=100", { method: "POST" });
        const d = await resp.json();
        if (!resp.ok) throw new Error(d.detail || ("HTTP " + resp.status));
        msg.textContent = "已补算 " + (d.reindexed || 0) + " 条，失败 " + (d.failed || 0) + "，剩余 " + (d.remaining || 0);
        await loadKbHealth();
    } catch (e) { msg.textContent = "补算失败：" + e.message; }
kbHealthReindex.disabled = false;
});

async function loadCrawlRuns() {
    const panel = document.getElementById("kb-crawl-runs-panel");
    const body = document.getElementById("kb-crawl-runs-body");
    const summary = document.getElementById("kb-crawl-runs-summary");
    if (!panel || !body || !summary) return;
    try {
        const resp = await fetch(API + "/crawl/runs?limit=10");
        if (!resp.ok) return;
        const data = await resp.json();
        const runs = data.runs || [];
        if (!runs.length) {
            summary.textContent = "📊 每轮抓取 → 知识库（暂无记录，下一轮开始）";
            return;
        }
        summary.textContent = "📊 每轮抓取 → 知识库（最近 " + runs.length + " 轮）";
        body.textContent = "";
        runs.forEach(function (r) {
            const row = document.createElement("div");
            row.className = "search-result-item";
            const when = String(r.started_at || "").slice(5, 16).replace("T", " ");
            const secs = Math.round(Number(r.duration_ms || 0) / 1000);
            row.textContent = when + " · 抓取 " + (r.fetched || 0) + " 条 · 新候选 "
                + (r.new_items || 0) + " · 入库 " + (r.ingested || 0) + " 篇 · 成功 "
                + (r.ok_sources || 0) + "/" + ((r.ok_sources || 0) + (r.failed_sources || 0))
                + " 源 · " + secs + "s";
            body.appendChild(row);
        });
    } catch (e) { /* 忽略 */ }
}


load();
loadStats();
loadKbHealth();
loadCrawlRuns();
loadGhWatches();
loadLearningHistory();
loadLearningReminders();
loadLearningReview();
loadPlanHistory();
