// 定时研究（automations）页：GET/POST /automations，POST /automations/{id}/run，DELETE
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const qEl = document.getElementById("auto-q");
const minEl = document.getElementById("auto-min");
const kindEl = document.getElementById("auto-kind");
const hoursEl = document.getElementById("auto-hours");
const saveEl = document.getElementById("auto-save");
const saveRowEl = document.getElementById("auto-save-row");
const createBtn = document.getElementById("auto-create");
const msgEl = document.getElementById("auto-msg");
const statsEl = document.getElementById("auto-stats");
const listEl = document.getElementById("auto-list");

function setMsg(text, isErr) {
    msgEl.textContent = text || "";
    msgEl.className = "msg" + (isErr ? " err" : "");
}

function updateKindUI() {
    const kind = kindEl ? kindEl.value : "qa";
    const isBriefing = kind === "briefing";
    const isAgent = kind === "agent";
    if (hoursEl) hoursEl.style.display = isBriefing ? "" : "none";
    if (saveRowEl) saveRowEl.style.display = isBriefing ? "" : "none";
    if (qEl) {
        if (isBriefing) {
            qEl.placeholder = "简报标题（可留空，自动生成）";
        } else if (isAgent) {
            qEl.placeholder = "交给 Agent 的任务，比如「总结知识库里关于 RAG 的文章要点」";
        } else {
            qEl.placeholder = "要定期研究的问题，比如「本周 AI 热点」";
        }
    }
}

async function api(path, opts) {
    const resp = await fetch(API + path, opts);
    let data = {};
    try { data = await resp.json(); } catch (e) {}
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    return data;
}

function fmtTime(v) {
    if (!v) return "还没跑过";
    return String(v).replace("T", " ").slice(0, 19);
}

function renderList(items) {
    listEl.innerHTML = "";
    if (!items.length) {
        const p = document.createElement("div");
        p.className = "empty";
        p.textContent = "还没有定时研究。上面输入一个问题 + 间隔分钟，点「新建」。";
        listEl.appendChild(p);
        return;
    }
    items.forEach(function (a) {
        const box = document.createElement("div");
        box.className = "auto-item";

        const q = document.createElement("div");
        q.className = "q";
        q.textContent = (a.kind === "briefing" ? "行业简报："
            : (a.kind === "agent" ? "Agent 任务：" : "")) + (a.query || "");
        box.appendChild(q);

        const meta = document.createElement("div");
        meta.className = "meta";
        meta.textContent =
            (a.kind === "briefing"
                ? "近 " + (a.hours || 24) + " 小时" + (a.save_to_kb ? " · 保存到知识库" : "")
                : (a.kind === "agent" ? "Agent 任务" : "RAG 问答"))
            + " · 每 " + a.interval_minutes + " 分钟 · 上次：" + fmtTime(a.last_run_at) +
            (a.enabled ? "" : " · 已停用");
        box.appendChild(meta);

        if (a.last_result) {
            const r = document.createElement("div");
            r.className = "result";
            r.textContent = a.last_result;
            box.appendChild(r);
        }

        if (a.last_run_status === "error") {
            const fail = document.createElement("div");
            fail.className = "result";
            fail.style.cssText = "color:#b91c1c;border-color:#fecaca;background:#fef2f2;";
            fail.textContent = "最近失败：" + (a.last_run_error || "未知错误");
            box.appendChild(fail);
        }

        const acts = document.createElement("div");
        acts.className = "actions";

        const run = document.createElement("button");
        run.className = "btn ghost";
        run.textContent = "▶ 立即跑";
        run.addEventListener("click", async function () {
            run.disabled = true;
            run.textContent = "跑中…";
            try {
                const res = await api("/automations/" + a.id + "/run", { method: "POST" });
                setMsg("已跑完：" + (res.headline || res.answer || "").slice(0, 60));
                await load();
            } catch (e) {
                setMsg("跑失败：" + e.message, true);
                run.disabled = false;
                run.textContent = "▶ 立即跑";
            }
        });
        acts.appendChild(run);

        const toggle = document.createElement("button");
        toggle.className = "btn ghost";
        toggle.textContent = a.enabled ? "停用" : "启用";
        toggle.addEventListener("click", async function () {
            toggle.disabled = true;
            try {
                await api("/automations/" + a.id, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ enabled: !a.enabled }),
                });
                setMsg(a.enabled ? "已停用该任务" : "已启用该任务");
                await load();
            } catch (e) {
                setMsg("操作失败：" + e.message, true);
                toggle.disabled = false;
            }
        });
        acts.appendChild(toggle);

        const editMin = document.createElement("button");
        editMin.className = "btn ghost";
        editMin.textContent = "改间隔";
        editMin.addEventListener("click", async function () {
            const raw = prompt("新的间隔（分钟，1–43200）", a.interval_minutes);
            if (raw === null) return;
            const minutes = Number(raw);
            if (!minutes || minutes < 1 || minutes > 43200) {
                setMsg("间隔必须在 1 到 43200 之间", true);
                return;
            }
            try {
                await api("/automations/" + a.id, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ interval_minutes: minutes }),
                });
                setMsg("已更新间隔为 " + minutes + " 分钟");
                await load();
            } catch (e) { setMsg("修改失败：" + e.message, true); }
        });
        acts.appendChild(editMin);

        if (a.kind === "briefing") {
            const editHours = document.createElement("button");
            editHours.className = "btn ghost";
            editHours.textContent = "改窗口";
            editHours.addEventListener("click", async function () {
                const raw = prompt("简报统计窗口（小时，1–720）", a.hours || 24);
                if (raw === null) return;
                const hours = Number(raw);
                if (!hours || hours < 1 || hours > 720) {
                    setMsg("窗口必须在 1 到 720 小时之间", true);
                    return;
                }
                try {
                    await api("/automations/" + a.id, {
                        method: "PATCH",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ hours: hours }),
                    });
                    setMsg("已更新统计窗口为近 " + hours + " 小时");
                    await load();
                } catch (e) { setMsg("修改失败：" + e.message, true); }
            });
            acts.appendChild(editHours);
        }

        const historyBox = document.createElement("div");
        historyBox.style.cssText = "margin-top:8px;display:none;";

        const historyBtn = document.createElement("button");
        historyBtn.className = "btn ghost";
        historyBtn.textContent = "历史";
        historyBtn.addEventListener("click", async function () {
            if (historyBox.style.display !== "none") {
                historyBox.style.display = "none";
                return;
            }
            historyBox.style.display = "";
            historyBox.textContent = "加载中…";
            try {
                const data = await api("/automations/" + a.id + "/runs?limit=5");
                const runs = data.runs || [];
                historyBox.innerHTML = "";
                if (!runs.length) {
                    historyBox.textContent = "还没有执行记录";
                    return;
                }
                runs.forEach(function (run) {
                    const line = document.createElement("div");
                    line.className = "result";
                    line.textContent = "#" + run.id + " · " + fmtTime(run.created_at)
                        + " · " + (run.status === "ok" ? "成功" : "失败")
                        + (run.elapsed_ms != null ? " · " + run.elapsed_ms + " ms" : "")
                        + "\n" + (run.status === "ok"
                            ? (run.result || "").slice(0, 300)
                            : (run.error || ""));
                    historyBox.appendChild(line);
                });
            } catch (e) {
                historyBox.textContent = "加载历史失败：" + e.message;
            }
        });
        acts.appendChild(historyBtn);

        const del = document.createElement("button");
        del.className = "btn ghost";
        del.textContent = "删除";
        del.addEventListener("click", async function () {
            if (!confirm("删除这条定时研究？")) return;
            try {
                await api("/automations/" + a.id, { method: "DELETE" });
                await load();
            } catch (e) { setMsg("删除失败：" + e.message, true); }
        });
        acts.appendChild(del);

        box.appendChild(acts);
        box.appendChild(historyBox);
        listEl.appendChild(box);
    });
}

async function loadStats() {
    if (!statsEl) return;
    try {
        const s = await api("/automations/runs/stats");
        if (!s.total) {
            statsEl.textContent = "执行统计：暂无执行记录";
            return;
        }
        let text = "执行统计：共 " + s.total + " 次 · 成功 " + s.ok +
            " · 失败 " + s.error + " · 失败率 " +
            ((Number(s.error_rate) || 0) * 100).toFixed(1) + "%";
        if (s.last_error) {
            text += " · 最近失败：" + String(s.last_error).slice(0, 120);
        }
        statsEl.textContent = text;
    } catch (e) {
        statsEl.textContent = "执行统计读取失败：" + e.message;
    }
}


async function load() {
    try {
        const data = await api("/automations");
        renderList(data.automations || []);
    } catch (e) {
        setMsg("加载失败：" + e.message, true);
    }
    await loadStats();
}

createBtn.addEventListener("click", async function () {
    const kind = kindEl ? kindEl.value : "qa";
    const query = qEl.value.trim();
    const minutes = Number(minEl.value) || 1440;
    const hours = Number(hoursEl && hoursEl.value) || 24;
    if (kind !== "briefing" && !query) {
        setMsg(kind === "agent" ? "请先填 Agent 任务内容" : "请先填问题", true);
        return;
    }
    try {
        await api("/automations", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                query: query,
                interval_minutes: minutes,
                kind: kind,
                hours: hours,
                save_to_kb: !!(saveEl && saveEl.checked),
            }),
        });
        qEl.value = "";
        setMsg(kind === "briefing" ? "已新建定时行业简报"
            : (kind === "agent" ? "已新建定时 Agent 任务" : "已新建定时研究"));
        await load();
    } catch (e) { setMsg("新建失败：" + e.message, true); }
});

if (kindEl) kindEl.addEventListener("change", updateKindUI);

qEl.addEventListener("keydown", function (e) {
    if (e.key === "Enter") createBtn.click();
});

updateKindUI();
load();
