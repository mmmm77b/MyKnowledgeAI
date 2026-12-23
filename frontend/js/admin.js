// 用户管理页（管理员）：GET /auth/users + PATCH /auth/users/{id} + DELETE
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const msg = document.getElementById("admin-msg");
const modeEl = document.getElementById("admin-mode");

function setMode(text) { if (modeEl) modeEl.textContent = text || ""; }
const wrap = document.getElementById("users-wrap");

function setMsg(text) { msg.textContent = text || ""; }

async function api(path, opts) {
    const resp = await fetch(API + path, opts);
    let data = {};
    try { data = await resp.json(); } catch (e) {}
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    return data;
}

function cell(text) {
    const td = document.createElement("td");
    td.textContent = text == null ? "" : String(text);
    return td;
}

function checkboxCell(checked, onChange) {
    const td = document.createElement("td");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!checked;
    cb.addEventListener("change", function () {
        onChange(cb.checked, cb, td, this);
    });
    td.appendChild(cb);
    return td;
}

async function loadUsers() {
    const data = await api("/auth/users");
    const users = data.users || [];
    wrap.innerHTML = "";

    if (!users.length) {
        setMsg("还没有用户——用下面的表单新建一个，或保持单机模式（不建用户也能用）。");
        wrap.appendChild(buildCreateForm());
        return;
    }

    wrap.appendChild(buildCreateForm());
    wrap.appendChild(buildUserTable(users));
}

// 新建用户表单（管理员直接用；不用去登录页注册）
function buildCreateForm() {
    const box = document.createElement("div");
    box.className = "create-user";
    box.style.cssText = "display:flex;gap:8px;align-items:center;margin:14px 0;flex-wrap:wrap;";

    const u = document.createElement("input");
    u.placeholder = "用户名（3-32 位）";
    u.style.cssText = "padding:6px 10px;border:1px solid #d0d7de;border-radius:6px;font-size:13px;";
    const p = document.createElement("input");
    p.type = "password";
    p.placeholder = "密码（至少 4 位）";
    p.style.cssText = u.style.cssText;
    const adm = document.createElement("label");
    adm.style.cssText = "font-size:13px;color:#374151;";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    adm.appendChild(cb);
    adm.appendChild(document.createTextNode(" 管理员"));

    const btn = document.createElement("button");
    btn.className = "btn";
    btn.textContent = "新建用户";
    btn.addEventListener("click", async function () {
        const username = u.value.trim();
        const password = p.value;
        if (!username || !password) { setMsg("用户名和密码都要填"); return; }
        try {
            await api("/auth/users", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ username: username, password: password,
                                       is_admin: cb.checked }),
            });
            setMsg("已创建用户 " + username);
            await loadUsers();
        } catch (e) { setMsg("创建失败：" + e.message); }
    });

    [u, p, adm, btn].forEach(function (el) { box.appendChild(el); });
    return box;
}

function buildUserTable(users) {
    const table = document.createElement("table");
    table.className = "users";
    const head = document.createElement("tr");
    ["ID", "用户名", "注册时间", "管理员", "禁用", "操作"].forEach(function (t) {
        const th = document.createElement("th");
        th.textContent = t;
        head.appendChild(th);
    });
    table.appendChild(head);

    users.forEach(function (u) {
        const tr = document.createElement("tr");
        tr.appendChild(cell(u.id));
        tr.appendChild(cell(u.username));
        tr.appendChild(cell(u.created_at));

        tr.appendChild(checkboxCell(u.is_admin, async function (val) {
            try {
                await api("/auth/users/" + u.id, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ is_admin: val }),
                });
                setMsg("已更新 " + u.username);
            } catch (e) { setMsg("失败：" + e.message); }
        }));

        tr.appendChild(checkboxCell(u.disabled, async function (val) {
            try {
                await api("/auth/users/" + u.id, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ disabled: val }),
                });
                setMsg("已更新 " + u.username);
            } catch (e) { setMsg("失败：" + e.message); }
        }));

        const act = document.createElement("td");
        const resetBtn = document.createElement("button");
        resetBtn.className = "btn";
        resetBtn.textContent = "重置密码";
        resetBtn.title = "重置该用户密码并使其所有会话下线";
        resetBtn.addEventListener("click", async function () {
            const pwd = prompt("为 " + u.username + " 设置新密码（至少 8 位）");
            if (pwd === null) return;
            try {
                await api("/auth/users/" + u.id + "/reset-password", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ new_password: pwd }),
                });
                setMsg("已重置 " + u.username + " 的密码，其所有会话已下线");
            } catch (e) { setMsg("重置失败：" + e.message); }
        });
        act.appendChild(resetBtn);

        const logoutBtn = document.createElement("button");
        logoutBtn.className = "btn";
        logoutBtn.textContent = "强制下线";
        logoutBtn.style.marginLeft = "6px";
        logoutBtn.addEventListener("click", async function () {
            if (!confirm("强制下线用户 " + u.username + " ？其已签发的登录令牌将立即失效")) return;
            try {
                await api("/auth/users/" + u.id + "/force-logout", { method: "POST" });
                setMsg("已强制下线 " + u.username);
            } catch (e) { setMsg("强制下线失败：" + e.message); }
        });
        act.appendChild(logoutBtn);

        const del = document.createElement("button");
        del.style.marginLeft = "6px";
        del.className = "btn";
        del.textContent = "删除";
        del.addEventListener("click", async function () {
            if (!confirm("确定删除用户 " + u.username + " ？")) return;
            try {
                await api("/auth/users/" + u.id, { method: "DELETE" });
                await loadUsers();
            } catch (e) { setMsg("删除失败：" + e.message); }
        });
        act.appendChild(del);
        tr.appendChild(act);

        table.appendChild(tr);
    });

    return table;
}

async function init() {
    try {
        const me = await api("/auth/me");
        if (me.auth_enabled === false) {
            setMode("当前没开鉴权（MKAI_AUTH=0）—— 本地单机模式，视作管理员。" +
                    "想在别处登录，就在下面新建用户并设 MKAI_AUTH=1。");
        } else if (!me.user || !me.user.is_admin) {
            setMsg("需要管理员权限。请用管理员账号登录。");
            return;
        }
        await loadUsers();
    } catch (e) {
        setMsg("加载失败：" + e.message);
    }
}

// 反馈统计（GET /feedback/stats）
async function loadFeedbackStats() {
    const el = document.getElementById("feedback-stats");
    if (!el) return;
    try {
        const s = await api("/feedback/stats");
        el.textContent = "有帮助 " + (s.likes || 0) + " · 没帮助 " + (s.dislikes || 0) +
            "   （共 " + (s.total || 0) + " 条）";
    } catch (e) { el.textContent = "反馈统计不可用：" + e.message; }
}

init();
loadFeedbackStats();
