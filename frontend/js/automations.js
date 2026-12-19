// 定时研究（automations）页：GET/POST /automations，POST /automations/{id}/run，DELETE
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const qEl = document.getElementById("auto-q");
const minEl = document.getElementById("auto-min");
const createBtn = document.getElementById("auto-create");
const msgEl = document.getElementById("auto-msg");
const listEl = document.getElementById("auto-list");

function setMsg(text, isErr) {
    msgEl.textContent = text || "";
    msgEl.className = "msg" + (isErr ? " err" : "");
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
        q.textContent = a.query;
        box.appendChild(q);

        const meta = document.createElement("div");
        meta.className = "meta";
        meta.textContent =
            "每 " + a.interval_minutes + " 分钟 · 上次：" + fmtTime(a.last_run_at) +
            (a.enabled ? "" : " · 已停用");
        box.appendChild(meta);

        if (a.last_result) {
            const r = document.createElement("div");
            r.className = "result";
            r.textContent = a.last_result;
            box.appendChild(r);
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
                setMsg("已跑完：" + (res.answer || "").slice(0, 60));
                await load();
            } catch (e) {
                setMsg("跑失败：" + e.message, true);
                run.disabled = false;
                run.textContent = "▶ 立即跑";
            }
        });
        acts.appendChild(run);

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
        listEl.appendChild(box);
    });
}

async function load() {
    try {
        const data = await api("/automations");
        renderList(data.automations || []);
    } catch (e) {
        setMsg("加载失败：" + e.message, true);
    }
}

createBtn.addEventListener("click", async function () {
    const query = qEl.value.trim();
    const minutes = Number(minEl.value) || 1440;
    if (!query) { setMsg("请先填问题", true); return; }
    try {
        await api("/automations", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ query: query, interval_minutes: minutes }),
        });
        qEl.value = "";
        setMsg("已新建定时研究");
        await load();
    } catch (e) { setMsg("新建失败：" + e.message, true); }
});

qEl.addEventListener("keydown", function (e) {
    if (e.key === "Enter") createBtn.click();
});

load();
