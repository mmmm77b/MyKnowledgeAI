// 登录页：调 /auth/login，成功（后端已写 HttpOnly Cookie）后跳回问答页。
// 后端没开鉴权（/auth/status 的 auth_enabled=false）时直接跳回问答页。

const API = window.MKAI_API_BASE || "http://127.0.0.1:8000";

const userInput = document.getElementById("login-user");
const passInput = document.getElementById("login-pass");
const msgEl = document.getElementById("login-msg");

function setMsg(text) {
    msgEl.textContent = text || "";
}

async function postJson(path, body) {
    const resp = await fetch(API + path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
    });
    let data = {};
    try { data = await resp.json(); } catch (e) {}
    if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
    return data;
}

async function login() {
    const username = userInput.value.trim();
    const password = passInput.value;
    if (!username || !password) { setMsg("请输入用户名和密码"); return; }

    setMsg("");
    try {
        const data = await postJson("/auth/login", { username: username, password: password });
        // token 已由后端写进 HttpOnly Cookie（JS 读不到）；这里只记用户名用于侧栏显示
        try { localStorage.setItem("mkai_username", data.username || username); } catch (e) {}
        window.location.href = "index.html";
    } catch (error) {
        setMsg("登录失败：" + error.message);
    }
}

async function register() {
    const username = userInput.value.trim();
    const password = passInput.value;
    if (!username || !password) { setMsg("请输入用户名和密码"); return; }

    setMsg("");
    try {
        await postJson("/auth/register", { username: username, password: password });
        await login();       // 注册成功直接登录
    } catch (error) {
        setMsg("注册失败：" + error.message);
    }
}

document.getElementById("login-btn").addEventListener("click", login);
document.getElementById("register-btn").addEventListener("click", register);
passInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); login(); }
});

// 没开鉴权就直接回问答页
fetch(API + "/auth/status")
    .then(function (r) { return r.json(); })
    .then(function (s) {
        if (!s.auth_enabled) window.location.href = "index.html";
    })
    .catch(function () { /* 后端没起：留在登录页 */ });
