// 应用外壳（Web 端统一导航）：给每个页面渲染同一套左侧栏。
// 用法：页面里放 <div id="app-sidebar"></div>（或靠 shell.css 的 .app-shell 布局），
//      本脚本在 DOM 里建出 nav；当前页对应的 menu-item 自动加 active。
//
// 这样 5 个页面就是同一个 web app 的 5 个路由，而不是 5 个孤立页面。

(function () {
    // ---------------------------------------------------------------- token & fetch
    // 登录后 token 存 localStorage['mkai_token']；全局 fetch 自动带上 Authorization。
    // 后端没开鉴权（MKAI_AUTH 未设）时这些都不影响。
    window.MKAI = window.MKAI || {};

    // ---------------------------------------------------------------- API 基地址
    // 优先级：localStorage['mkai_api'] → ?api= → 同源 /api（nginx 反代）→ 默认 8000。
    // nginx 容器里 /api/health 能通（反代到 backend）→ 用相对路径 /api（同源，无 CORS）。
    window.MKAI_API_BASE = (function () {
        try {
            const saved = localStorage.getItem("mkai_api");
            if (saved) return saved;
        } catch (e) { /* 隐私模式下 localStorage 可能不可用 */ }
        const fromQuery = new URLSearchParams(window.location.search).get("api");
        if (fromQuery) return fromQuery;
        if (window.location.protocol === "http:" || window.location.protocol === "https:") {
            try {
                const xhr = new XMLHttpRequest();
                xhr.open("GET", "/api/health", false);   // 同步探测（本地，毫秒级）
                xhr.send(null);
                if (xhr.status === 200) return "/api";
            } catch (e) { /* 没有反代 → 用默认 */ }
        }
        return "http://127.0.0.1:8000";
    })();

    window.MKAI.getToken = function () {
        try { return localStorage.getItem("mkai_token") || ""; } catch (e) { return ""; }
    };
    window.MKAI.setToken = function (t) {
        try { localStorage.setItem("mkai_token", t || ""); } catch (e) {}
    };
    window.MKAI.clearToken = function () {
        try { localStorage.removeItem("mkai_token"); } catch (e) {}
    };
    window.MKAI.username = function () {
        try { return localStorage.getItem("mkai_username") || ""; } catch (e) { return ""; }
    };

    // 包一层 fetch：先加 Authorization 头；401（非公开 auth 接口）→ 跳登录页
    if (!window.__mkaiFetchWrapped) {
        window.__mkaiFetchWrapped = true;
        const _origFetch = window.fetch.bind(window);
        window.fetch = function (input, init) {
            init = Object.assign({}, init || {});
            const url = typeof input === "string" ? input : (input && input.url) || "";
            const token = window.MKAI.getToken();
            // 只有 login/register/status 是公开的；/auth/users 之类要带 token
            const isPublicAuth = /\/auth\/(login|register|status)(\?|$)/.test(url);
            if (token && !isPublicAuth) {
                init.headers = Object.assign({}, init.headers || {});
                if (!init.headers.Authorization) {
                    init.headers.Authorization = "Bearer " + token;
                }
            }
            return _origFetch(input, init).then(function (resp) {
                if (resp.status === 401 && !isPublicAuth) {
                    window.MKAI.clearToken();
                    if (!/login\.html/.test(window.location.pathname)) {
                        window.location.href = "login.html";
                    }
                }
                return resp;
            });
        };
    }

    // 菜单定义：id 判当前页用；file 是 "current" 判断依据
    const PAGES = [
        { file: "index.html", href: "index.html", icon: "💬", label: "AI 知识问答" },
        { file: "library.html", href: "library.html", icon: "📚", label: "我的知识库" },
        { file: "hotspots.html", href: "hotspots.html", icon: "🔥", label: "AI 热点" },
        { file: "sources.html", href: "sources.html", icon: "🔧", label: "抓取设置" },
        { file: "agent.html", href: "agent.html", icon: "🤖", label: "ReAct Agent" },
        { file: "automations.html", href: "automations.html", icon: "⏰", label: "定时研究" },
        { file: "settings.html", href: "settings.html", icon: "⚙️", label: "设置" },
        { file: "admin.html", href: "admin.html", icon: "👥", label: "用户管理" },
    ];

    function currentFile() {
        const path = window.location.pathname.split("/").pop();
        return path || "index.html";
    }

    function buildSidebar() {
        const aside = document.createElement("aside");
        aside.className = "sidebar";

        // logo
        const logo = document.createElement("div");
        logo.className = "logo";
        logo.innerHTML =
            '<h2>MyKnowledgeAI</h2><p>个人 AI 知识中枢</p>';
        aside.appendChild(logo);

        // 只有问答页要「新建对话 + 会话列表」
        const isChat = currentFile() === "index.html";
        if (isChat) {
            const btn = document.createElement("button");
            btn.className = "new-chat-btn";
            btn.id = "new-chat-btn";
            btn.textContent = "+ 新建对话";
            aside.appendChild(btn);

            const list = document.createElement("div");
            list.className = "session-list";
            list.id = "session-list";
            aside.appendChild(list);
        }

        // 菜单
        const menu = document.createElement("div");
        menu.className = "sidebar-menu";
        const cf = currentFile();
        PAGES.forEach(function (p) {
            const a = document.createElement("a");
            a.className = "menu-item" + (p.file === cf ? " active" : "");
            a.href = p.href;
            a.style.display = "block";
            a.style.textDecoration = "none";
            a.textContent = p.icon + " " + p.label;
            menu.appendChild(a);
        });
        aside.appendChild(menu);

        // footer
        const foot = document.createElement("div");
        foot.className = "sidebar-footer";
        foot.textContent = "本地优先 · 私有知识库";
        aside.appendChild(foot);

        // 登录用户：显示用户名 + 退出
        const uname = window.MKAI.username();
        if (window.MKAI.getToken() && uname) {
            const box = document.createElement("div");
            box.style.cssText = "margin-top:8px;font-size:12px;color:#656d76;display:flex;justify-content:space-between;align-items:center;";
            const name = document.createElement("span");
            name.textContent = "👤 " + uname;
            const out = document.createElement("a");
            out.href = "#";
            out.textContent = "退出";
            out.style.color = "#1f2328";
            out.addEventListener("click", async function (e) {
                e.preventDefault();
                // 先通知后端吊销 token（失败也继续本地退出，不能让用户卡住）
                try {
                    await window.fetch(window.MKAI_API_BASE + "/auth/logout", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: "{}",
                    });
                } catch (err) { /* 离线/后端挂了也要能退出 */ }
                window.MKAI.clearToken();
                try { localStorage.removeItem("mkai_username"); } catch (err) {}
                window.location.href = "login.html";
            });
            box.appendChild(name);
            box.appendChild(out);
            aside.appendChild(box);
        }

        return aside;
    }

    function mount() {
        // 只有放了 #app-sidebar 占位的页面才渲染侧栏（login.html 没有 → 不渲染）
        const slot = document.getElementById("app-sidebar");
        if (slot) {
            slot.replaceWith(buildSidebar());
        }
    }

    // 关键：脚本要同步执行（放在 <div id="app-sidebar"> 之后）——
    // 这样 app.js 里 getElementById("new-chat-btn") 拿得到 shell 建出来的元素。
    mount();
})();
