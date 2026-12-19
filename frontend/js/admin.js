// 用户管理页（管理员）：GET /auth/users + PATCH /auth/users/{id} + DELETE
const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const msg = document.getElementById("admin-msg");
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
        setMsg("还没有用户。注册第一个用户会自动成为管理员。");
        return;
    }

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
        const del = document.createElement("button");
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

    wrap.appendChild(table);
}

async function init() {
    try {
        const me = await api("/auth/me");
        if (me.auth_enabled === false) {
            setMsg("当前没开鉴权（MKAI_AUTH=0）—— 本地单机模式，视作管理员。");
        } else if (!me.user || !me.user.is_admin) {
            setMsg("需要管理员权限。请用管理员账号登录。");
            return;
        }
        await loadUsers();
    } catch (e) {
        setMsg("加载失败：" + e.message);
    }
}

init();
