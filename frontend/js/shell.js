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
            // 带上同源 Cookie（为将来 HttpOnly Cookie 鉴权铺路；当前无 Cookie 也不影响）
            if (init.credentials === undefined) init.credentials = "same-origin";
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
    // Lucide 风格线性图标路径（统一 24 网格、currentColor、装饰性）
    const ICONS = {
        chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8M8 13h5"/>',
        library: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
        hotspots: '<path d="M12 22a7 7 0 0 0 7-7c0-4-2.5-7-5-9 0 3-1.5 5-3.5 6.5C9.5 9.5 9 6 7 4 6.5 8 5 10 5 15a7 7 0 0 0 7 7z"/><path d="M12 18c1.7 0 3-1.3 3-3 0-1.2-.6-2.2-1.5-3-.3 1.3-1 2-2 2.7-.9.6-1.5 1.4-1.5 2.3 0 1 .7 1 2 1z"/>',
        sources: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
        agent: '<rect x="4" y="8" width="16" height="12" rx="2"/><path d="M12 8V4M8 4h8M9 13h.01M15 13h.01M9 17h6"/>',
        automations: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
        notifications: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
        settings: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
        admin: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
        plus: '<path d="M12 5v14M5 12h14"/>',
        user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    };

    const PAGES = [
        { file: "index.html", href: "index.html", icon: "chat", label: "AI 知识问答" },
        { file: "library.html", href: "library.html", icon: "library", label: "我的知识库" },
        { file: "hotspots.html", href: "hotspots.html", icon: "hotspots", label: "AI 热点" },
        { file: "sources.html", href: "sources.html", icon: "sources", label: "抓取设置" },
        { file: "agent.html", href: "agent.html", icon: "agent", label: "ReAct Agent" },
        { file: "automations.html", href: "automations.html", icon: "automations", label: "定时研究" },
        { file: "notifications.html", href: "notifications.html", icon: "notifications", label: "通知中心" },
        { file: "settings.html", href: "settings.html", icon: "settings", label: "设置" },
        { file: "admin.html", href: "admin.html", icon: "admin", label: "用户管理" },
    ];

    function icon(name, className) {
        const span = document.createElement("span");
        span.className = className || "menu-icon";
        span.setAttribute("aria-hidden", "true");
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("focusable", "false");
        svg.innerHTML = ICONS[name] || "";
        span.appendChild(svg);
        return span;
    }

    function currentFile() {
        const path = window.location.pathname.split("/").pop();
        return path || "index.html";
    }

    let notificationLink = null;

    async function refreshNotificationBadge() {
        if (!notificationLink) return;
        try {
            const response = await window.fetch(
                window.MKAI_API_BASE + "/notifications/unread-count");
            if (!response.ok) return;
            const data = await response.json();
            const count = Number(data.unread || 0);
            const badge = notificationLink.querySelector(".menu-badge");
            if (!badge) return;
            if (count > 0) {
                badge.textContent = count > 99 ? "99+" : String(count);
                badge.style.display = "inline-block";
                notificationLink.setAttribute("aria-label", "通知中心（" + count + " 条未读）");
            } else {
                badge.textContent = "";
                badge.style.display = "none";
                notificationLink.setAttribute("aria-label", "通知中心");
            }
        } catch (error) { /* 未读徽标失败不影响页面 */ }
    }
    window.MKAI.refreshNotificationBadge = refreshNotificationBadge;

    function buildSidebar() {
        const aside = document.createElement("aside");
        aside.className = "sidebar";

        // logo
        const logo = document.createElement("div");
        logo.className = "logo";
        const lockup = document.createElement("div");
        lockup.className = "brand-lockup";
        const mark = document.createElement("span");
        mark.className = "brand-mark";
        mark.setAttribute("aria-hidden", "true");
        mark.textContent = "MK";
        const wordmark = document.createElement("div");
        const brand = document.createElement("h2");
        brand.textContent = "MyKnowledgeAI";
        const tagline = document.createElement("p");
        tagline.textContent = "个人 AI 知识中枢";
        wordmark.appendChild(brand);
        wordmark.appendChild(tagline);
        lockup.appendChild(mark);
        lockup.appendChild(wordmark);
        logo.appendChild(lockup);
        aside.appendChild(logo);

        // 只有问答页要「新建对话 + 会话列表」
        const isChat = currentFile() === "index.html";
        if (isChat) {
            const btn = document.createElement("button");
            btn.className = "new-chat-btn";
            btn.id = "new-chat-btn";
            btn.title = "新建对话";
            btn.appendChild(icon("plus", "button-icon"));
            const newChatLabel = document.createElement("span");
            newChatLabel.className = "new-chat-label";
            newChatLabel.textContent = "新建对话";
            btn.appendChild(newChatLabel);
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
            a.title = p.label;
            a.setAttribute("aria-label", p.label);
            if (p.file === cf) a.setAttribute("aria-current", "page");
            a.appendChild(icon(p.icon));
            const label = document.createElement("span");
            label.className = "menu-label";
            label.textContent = p.label;
            a.appendChild(label);
            if (p.file === "notifications.html") {
                notificationLink = a;
                const badge = document.createElement("span");
                badge.className = "menu-badge";
                badge.setAttribute("aria-label", "未读通知");
                badge.style.cssText = "display:none;margin-left:auto;min-width:18px;"
                    + "padding:1px 5px;border-radius:999px;background:#2563eb;color:#fff;"
                    + "font-size:11px;line-height:16px;text-align:center;";
                a.appendChild(badge);
            }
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
            box.className = "sidebar-account";
            const name = document.createElement("span");
            name.className = "sidebar-username";
            name.appendChild(icon("user"));
            const nameText = document.createElement("span");
            nameText.textContent = uname;
            name.appendChild(nameText);
            const out = document.createElement("a");
            out.href = "#";
            out.textContent = "退出";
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
            refreshNotificationBadge();
            window.addEventListener("focus", refreshNotificationBadge);
            window.addEventListener("mkai-notifications-changed", refreshNotificationBadge);
            setInterval(refreshNotificationBadge, 60000);
        }
    }

    // 关键：脚本要同步执行（放在 <div id="app-sidebar"> 之后）——
    // 这样 app.js 里 getElementById("new-chat-btn") 拿得到 shell 建出来的元素。
    mount();
})();
