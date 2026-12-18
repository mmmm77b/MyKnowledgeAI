// 应用外壳（Web 端统一导航）：给每个页面渲染同一套左侧栏。
// 用法：页面里放 <div id="app-sidebar"></div>（或靠 shell.css 的 .app-shell 布局），
//      本脚本在 DOM 里建出 nav；当前页对应的 menu-item 自动加 active。
//
// 这样 5 个页面就是同一个 web app 的 5 个路由，而不是 5 个孤立页面。

(function () {
    // 菜单定义：id 判当前页用；file 是 "current" 判断依据
    const PAGES = [
        { file: "index.html", href: "index.html", icon: "💬", label: "AI 知识问答" },
        { file: "library.html", href: "library.html", icon: "📚", label: "我的知识库" },
        { file: "hotspots.html", href: "hotspots.html", icon: "🔥", label: "AI 热点" },
        { file: "sources.html", href: "sources.html", icon: "🔧", label: "抓取设置" },
        { file: "agent.html", href: "agent.html", icon: "🤖", label: "ReAct Agent" },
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

        return aside;
    }

    function mount() {
        const slot = document.getElementById("app-sidebar");
        if (slot) {
            slot.replaceWith(buildSidebar());
        } else if (!document.querySelector(".sidebar")) {
            // 没有占位的页面：直接插到 body 最前面
            document.body.insertBefore(buildSidebar(), document.body.firstChild);
        }
    }

    // 关键：脚本要同步执行（放在 <div id="app-sidebar"> 之后）——
    // 这样 app.js 里 getElementById("new-chat-btn") 拿得到 shell 建出来的元素。
    mount();
})();
