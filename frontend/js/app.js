// 问答页逻辑：多轮对话 + 流式渲染
// 依赖 api.js（提供 API_BASE），index.html 里先引 api.js 再引本文件。

const CHAT_STREAM_URL = API_BASE + "/chat/stream";

// 会话 id 持久化：刷新页面后能续上同一段对话，而不是新建一堆单轮会话
function getStoredSessionId() {
    try {
        const v = localStorage.getItem("mkai_session_id");
        return v ? Number(v) : null;
    } catch (e) { return null; }
}
function setStoredSessionId(id) {
    try {
        if (id === null || id === undefined) {
            localStorage.removeItem("mkai_session_id");
        } else {
            localStorage.setItem("mkai_session_id", String(id));
        }
    } catch (e) { /* 隐私模式等场景忽略 */ }
}

// 资讯范围也持久化：刷新后保持用户上次选择的「全部 / 近 24h / 近 7d」。
const PUBLISHED_WINDOWS = ["0", "24", "168"];
function getStoredPublishedWindow() {
    try {
        const v = localStorage.getItem("mkai_published_window");
        return PUBLISHED_WINDOWS.includes(v) ? v : "0";
    } catch (e) { return "0"; }
}
function setStoredPublishedWindow(value) {
    try {
        if (PUBLISHED_WINDOWS.includes(String(value))) {
            localStorage.setItem("mkai_published_window", String(value));
        }
    } catch (e) { /* 隐私模式等场景忽略 */ }
}

// 知识空间筛选也持久化："" = 全部知识，0 = 未分组，N = 空间 id。
const CHAT_SPACE_KEY = "mkai_chat_space";
function getStoredChatSpace() {
    try { return localStorage.getItem(CHAT_SPACE_KEY) || ""; } catch (e) { return ""; }
}
function setStoredChatSpace(value) {
    try {
        if (value) {
            localStorage.setItem(CHAT_SPACE_KEY, String(value));
        } else {
            localStorage.removeItem(CHAT_SPACE_KEY);
        }
    } catch (e) { /* 隐私模式等场景忽略 */ }
}

// 思考模式（qwen3 think）持久化：默认关；开了首字约慢 8 秒，但回答更深。
const CHAT_THINK_KEY = "mkai_chat_think";
function getStoredChatThink() {
    try { return localStorage.getItem(CHAT_THINK_KEY) === "1"; } catch (e) { return false; }
}
function setStoredChatThink(enabled) {
    try {
        if (enabled) {
            localStorage.setItem(CHAT_THINK_KEY, "1");
        } else {
            localStorage.removeItem(CHAT_THINK_KEY);
        }
    } catch (e) { /* 隐私模式等场景忽略 */ }
}

// 当前会话 id（从 localStorage 恢复；null = 还没开始）
let currentSessionId = getStoredSessionId();

// 当前正在进行的流式请求（用于生成中切换会话/新建对话时中断旧请求）
let activeController = null;

// 获取网页元素
const questionInput = document.getElementById("question-input");
const sendBtn = document.getElementById("send-btn");
const stopBtn = document.getElementById("stop-btn");
const chatMessages = document.getElementById("chat-messages");
const welcomeMessage = document.querySelector(".welcome-message");
const newChatBtn = document.getElementById("new-chat-btn");
const publishedWindow = document.getElementById("published-window");
if (publishedWindow) {
    publishedWindow.value = getStoredPublishedWindow();
    publishedWindow.addEventListener("change", function () {
        setStoredPublishedWindow(publishedWindow.value);
    });
}

// 知识空间下拉："" = 全部知识（不传 space_id，后端默认全库检索）、0 = 未分组、N = 空间
const chatSpace = document.getElementById("chat-space");
if (chatSpace) {
    chatSpace.addEventListener("change", function () {
        setStoredChatSpace(chatSpace.value);
    });
}

function currentChatSpaceId() {
    if (!chatSpace || chatSpace.value === "") return null;
    const n = Number(chatSpace.value);
    return Number.isFinite(n) ? n : null;
}

const chatThink = document.getElementById("chat-think");
const chatThinkState = document.getElementById("chat-think-state");
function renderChatThinkState() {
    if (chatThinkState) chatThinkState.textContent = chatThink && chatThink.checked ? "开启" : "关闭";
}
if (chatThink) {
    chatThink.checked = getStoredChatThink();
    renderChatThinkState();
    chatThink.addEventListener("change", function () {
        setStoredChatThink(chatThink.checked);
        renderChatThinkState();
    });
}

async function loadChatSpaces() {
    if (!chatSpace) return;
    let spaces = [];
    let ungrouped = 0;
    try {
        const data = await apiGet("/spaces");
        spaces = data.spaces || [];
        ungrouped = data.ungrouped || 0;
    } catch (e) {
        spaces = [];
        ungrouped = 0;
    }
    const prev = chatSpace.value || getStoredChatSpace();
    chatSpace.innerHTML = "";
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "全部知识";
    chatSpace.appendChild(allOpt);
    const ungroupedOpt = document.createElement("option");
    ungroupedOpt.value = "0";
    ungroupedOpt.textContent = "未分组 (" + ungrouped + ")";
    chatSpace.appendChild(ungroupedOpt);
    spaces.forEach(function (item) {
        const opt = document.createElement("option");
        opt.value = String(item.id);
        opt.textContent = item.name + " (" + (item.document_count || 0) + ")";
        chatSpace.appendChild(opt);
    });
    const exists = !!prev && [...chatSpace.options].some(function (o) { return o.value === prev; });
    chatSpace.value = exists ? prev : "";
    if (prev && !exists) {
        // 记住的空间已被删除/归档不可见 → 回退全部知识并清掉记忆
        setStoredChatSpace("");
    }
}

// 添加聊天消息（scroll=false 时批量渲染历史不逐条滚动）
function addMessage(role, content, scroll = true) {
    const messageDiv = document.createElement("div");
    messageDiv.className = `message ${role}`;
    const roleName = role === "user" ? "你" : "AI 助手";

    const title = document.createElement("div");
    title.className = "message-role";
    title.textContent = roleName;

    const text = document.createElement("div");
    text.className = "message-content";
    text.textContent = content;

    messageDiv.appendChild(title);
    messageDiv.appendChild(text);
    chatMessages.appendChild(messageDiv);
    if (scroll) {
        messageDiv.scrollIntoView({ behavior: "smooth", block: "end" });
    }
    return messageDiv;
}

// 反馈：回答下面的 👍 / 👎
// 当前用户已点过的反馈（question -> rating），渲染历史消息时用来标「已点过」
const FEEDBACK_MAP = new Map();

async function loadFeedback() {
    try {
        const data = await (await fetch(API_BASE + "/feedback")).json();
        (data.feedback || []).forEach(function (f) {
            if (f.question && !FEEDBACK_MAP.has(f.question)) {
                FEEDBACK_MAP.set(f.question, f.rating);
            }
        });
    } catch (e) { /* 失败不影响主流程 */ }
}

function addFeedback(messageDiv, question, answer) {
    if (messageDiv.querySelector(".feedback-bar")) return;
    const bar = document.createElement("div");
    bar.className = "feedback-bar";

    // 已经点过的 → 直接显示结果，不再给两个按钮
    const done = FEEDBACK_MAP.get(question);
    if (done === 1 || done === -1) {
        bar.textContent = done === 1 ? "已反馈：有帮助" : "已反馈：没帮助";
        messageDiv.appendChild(bar);
        return;
    }

    function makeBtn(label, rating) {
        const b = document.createElement("button");
        b.textContent = label;
        b.setAttribute("aria-label", rating === 1 ? "有帮助" : "没帮助");
        b.addEventListener("click", async function () {
            bar.querySelectorAll("button").forEach(function (x) { x.disabled = true; });
            try {
                const resp = await fetch(API_BASE + "/feedback", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ question: question, answer: answer, rating: rating }),
                });
                if (!resp.ok) throw new Error("HTTP " + resp.status);
                FEEDBACK_MAP.set(question, rating);
                bar.textContent = rating === 1 ? "已反馈：有帮助" : "已反馈：没帮助";
            } catch (e) {
                bar.textContent = "反馈失败：" + e.message;
            }
        });
        return b;
    }

    bar.appendChild(makeBtn("有帮助", 1));
    bar.appendChild(makeBtn("没帮助", -1));
    messageDiv.appendChild(bar);
}

// 渲染引用来源
function renderSources(container, sources) {
    container.innerHTML = "";
    if (!sources || sources.length === 0) return;

    const sourcesDiv = document.createElement("div");
    sourcesDiv.className = "sources";
    const sourceTitle = document.createElement("strong");
    sourceTitle.textContent = "参考知识片段";
    sourcesDiv.appendChild(sourceTitle);

    const MAX_PREVIEW = 160;   // 每条片段最多显示的字数
    sources.forEach(function (source, index) {
        const sourceItem = document.createElement("div");
        sourceItem.className = "source-item";
        sourceItem.dataset.citeN = String(source.n || (index + 1));
        // 压缩空白（老数据切片里可能有大量网页噪音换行）+ 截断
        let text = (source.content || "")
            .replace(/\s+/g, " ")
            .trim();
        if (text.length > MAX_PREVIEW) text = text.slice(0, MAX_PREVIEW) + "…";
        const num = source.n || (index + 1);
        const title = (source.title || "").trim();
        // score 是 RRF 融合分，不是余弦相似度，不展示原始数值避免误读。
        sourceItem.appendChild(document.createTextNode(
            `[${num}]${title ? " " + title : ""}：${text}`
        ));
        const links = window.MKAISourceLinks;
        const docUrl = links ? links.documentUrl(source.document_id) : null;
        if (docUrl) {
            const link = document.createElement("a");
            link.className = "source-document-link";
            link.href = docUrl;
            link.textContent = "查看原文档";
            link.setAttribute("aria-label", `查看来源 ${num} 的原文档`);
            sourceItem.appendChild(link);
        }
        sourcesDiv.appendChild(sourceItem);
    });
    container.appendChild(sourcesDiv);
}

// 用成熟库 marked 渲染 Markdown，再用 DOMPurify 清洗（不依赖 CDN，vendor 在 frontend/vendor）
function renderMarkdownContent(contentEl, text) {
    if (!contentEl) return;
    const raw = String(text || "");
    if (window.marked && window.DOMPurify) {
        try {
            const html = window.marked.parse(raw, { gfm: true, breaks: true });
            contentEl.innerHTML = window.DOMPurify.sanitize(html);
            contentEl.classList.add("markdown");
            return;
        } catch (e) { /* 渲染失败退回纯文本 */ }
    }
    contentEl.classList.remove("markdown");
    contentEl.textContent = raw;
}

// 把回答里的 [n] 变成可点的引用角标（点击滚到对应来源片段）；走文本节点，保留 Markdown 结构
function decorateCitations(contentEl, answerMessage) {
    if (!contentEl) return;
    const walker = document.createTreeWalker(contentEl, NodeFilter.SHOW_TEXT, null);
    const nodes = [];
    let node;
    while ((node = walker.nextNode())) nodes.push(node);
    nodes.forEach(function (textNode) {
        const text = textNode.nodeValue || "";
        if (!/\[(\d{1,2})\]/.test(text)) return;
        const parent = textNode.parentElement;
        if (parent && parent.closest && parent.closest("pre, code")) return;
        const re = /\[(\d{1,2})\]/g;
        const frag = document.createDocumentFragment();
        let last = 0;
        let m;
        while ((m = re.exec(text)) !== null) {
            if (m.index > last) frag.appendChild(document.createTextNode(text.slice(last, m.index)));
            const n = m[1];
            const span = document.createElement("span");
            span.className = "cite";
            span.textContent = "[" + n + "]";
            span.title = "查看引用来源 " + n;
            span.addEventListener("click", function () {
                const target = answerMessage.querySelector('.source-item[data-cite-n="' + n + '"]');
                if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
            });
            frag.appendChild(span);
            last = re.lastIndex;
        }
        if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
        if (textNode.parentNode) textNode.parentNode.replaceChild(frag, textNode);
    });
}

// 回答操作：复制（Open WebUI / LibreChat 等聊天 UI 的常见最小操作）
function addMessageActions(messageDiv, text) {
    if (!messageDiv || !text || messageDiv.querySelector(".message-actions")) return;
    const bar = document.createElement("div");
    bar.className = "message-actions";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "复制";
    copy.addEventListener("click", async function () {
        try {
            await navigator.clipboard.writeText(text);
            copy.textContent = "已复制";
        } catch (e) { copy.textContent = "复制失败"; }
        setTimeout(function () { copy.textContent = "复制"; }, 1500);
    });
    bar.appendChild(copy);
    messageDiv.appendChild(bar);
}

// 发送问题给后端（流式 + 多轮）
async function sendMessage() {
    const question = questionInput.value.trim();
    if (!question) { alert("请输入问题！"); return; }

    // 中断上一个仍在进行的请求（快速连发 / 上一轮没结束就发新的）
    if (activeController) {
        activeController.abort();
    }
    const controller = new AbortController();
    activeController = controller;

    welcomeMessage.style.display = "none";
    addMessage("user", question);
    questionInput.value = "";
    sendBtn.disabled = true;
    sendBtn.textContent = "检索中...";
    if (stopBtn) stopBtn.style.display = "";

    const answerMessage = addMessage("ai", "");
    const contentEl = answerMessage.querySelector(".message-content");
    const sourcesSlot = document.createElement("div");
    answerMessage.appendChild(sourcesSlot);

    const startedAt = performance.now();
    let firstTokenAt = null;
    let text = "";

    try {
        // 多轮：提问前确保有会话 id（没有就新建一个）
        if (currentSessionId === null) {
            const created = await apiPost("/sessions", { title: question.slice(0, 40) });
            currentSessionId = created.id;
            setStoredSessionId(created.id);   // 持久化，刷新后续上
            renderSessionList();   // 先显示占位标题（首问截断）
            // 后端会后台用 AI 总结标题（约 2 秒），之后再刷一次拿到新标题
            setTimeout(() => renderSessionList(), 2500);
        }

        const chatBody = {
            question: question,
            top_k: 3,
            think: !!(chatThink && chatThink.checked),
            session_id: currentSessionId,   // 多轮：带上会话 id
            published_within_hours: Number(publishedWindow.value) || 0,
        };
        const chatSpaceId = currentChatSpaceId();
        if (chatSpaceId !== null) chatBody.space_id = chatSpaceId;
        const response = await fetch(CHAT_STREAM_URL, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(chatBody),
            signal: controller.signal,   // 允许中断
        });

        if (!response.ok || !response.body) {
            throw new Error(`请求失败，状态码：${response.status}`);
        }

        // 后端在流里会返回 session_id（见下面的解析），但这里先不从流里读，
        // 改用轮询 sessions 接口获取最新 id（简单可靠）。
        const reader = response.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });

            const chunks = buffer.split("\n\n");
            buffer = chunks.pop();

            for (const chunk of chunks) {
                const line = chunk.trim();
                if (!line.startsWith("data:")) continue;
                let event;
                try { event = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }

                if (event.type === "sources") {
                    renderSources(sourcesSlot, event.sources || []);
                    sendBtn.textContent = "生成中...";
                } else if (event.type === "token") {
                    if (firstTokenAt === null) {
                        firstTokenAt = (performance.now() - startedAt) / 1000;
                        console.log(`首字延迟：${firstTokenAt.toFixed(2)}s`);
                    }
                    text += event.text;
                    contentEl.textContent = text;
                    answerMessage.scrollIntoView({ behavior: "smooth", block: "end" });
                } else if (event.type === "error") {
                    throw new Error(event.message);
                }
            }
        }

        if (!text) contentEl.textContent = "（没有生成内容）";
        else {
            renderMarkdownContent(contentEl, text);
            decorateCitations(contentEl, answerMessage);
            addFeedback(answerMessage, question, text);
            addMessageActions(answerMessage, text);
        }
    } catch (error) {
        // 用户主动中断（新建对话/切换会话/连发）：静默返回，不显示错误
        if (error.name === "AbortError") {
            if (text) {
                renderMarkdownContent(contentEl, text);
                decorateCitations(contentEl, answerMessage);
            }
            return;
        }
        contentEl.textContent =
            (text ? text + "\n\n" : "") +
            "请求失败：" + error.message +
            "\n请检查 FastAPI 服务是否正常运行。";
        console.error("聊天请求错误：", error);
    } finally {
        // 只有自己还是活跃请求时才恢复按钮（否则会把新请求的按钮误改）
        if (activeController === controller) {
            activeController = null;
            sendBtn.disabled = false;
            sendBtn.textContent = "发送";
            if (stopBtn) stopBtn.style.display = "none";
            questionInput.focus();
        }
    }
}

// 新建对话：清空当前会话、聊天区，取消所有高亮
function newChat() {
    // 中断正在进行的生成，避免它的结果污染新对话界面
    if (activeController) {
        activeController.abort();
        activeController = null;
    }
    sendBtn.disabled = false;
    sendBtn.textContent = "发送";

    currentSessionId = null;
    setStoredSessionId(null);   // 清掉持久化，下次提问才建新会话
    chatMessages.innerHTML = "";
    welcomeMessage.style.display = "";
    highlightSession(null);
    questionInput.focus();
}

// 高亮指定会话（null 表示无选中）
function highlightSession(sessionId) {
    document.querySelectorAll(".session-item").forEach(function (item) {
        if (item.dataset.id === String(sessionId)) {
            item.classList.add("active");
        } else {
            item.classList.remove("active");
        }
    });
}

// 历史会话搜索与重命名
let SESSION_QUERY = "";
let SESSION_CACHE = [];

function ensureSessionSearch() {
    const container = document.getElementById("session-list");
    if (!container || !container.parentNode) return null;
    let input = document.getElementById("session-search");
    if (!input) {
        input = document.createElement("input");
        input.type = "search";
        input.id = "session-search";
        input.className = "session-search";
        input.placeholder = "搜索会话标题…";
        input.setAttribute("aria-label", "搜索历史会话");
        input.style.cssText = "width:100%;box-sizing:border-box;font-size:12px;" +
            "padding:6px 8px;margin:0 0 8px;border:1px solid #d0d7de;" +
            "border-radius:6px;background:#fff;";
        container.parentNode.insertBefore(input, container);
        input.addEventListener("input", function () {
            SESSION_QUERY = input.value.trim().toLowerCase();
            renderSessionItems(SESSION_CACHE);
        });
    }
    return input;
}

function exportSession(sessionId) {
    const link = document.createElement("a");
    link.href = API_BASE + "/sessions/" + sessionId + "/export?format=markdown";
    link.target = "_blank";
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
}

async function renameSession(sessionId, currentTitle) {
    const input = prompt("重命名会话（最多 60 字）", currentTitle || "");
    if (input === null) return;
    const title = input.replace(/\s+/g, " ").trim();
    if (!title) {
        alert("会话标题不能为空");
        return;
    }
    try {
        const resp = await fetch(API_BASE + "/sessions/" + sessionId, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: title }),
        });
        let data = {};
        try { data = await resp.json(); } catch (e) {}
        if (!resp.ok) throw new Error(data.detail || ("HTTP " + resp.status));
        await renderSessionList();
    } catch (e) {
        alert("重命名失败：" + e.message);
    }
}

function renderSessionItems(sessions) {
    const container = document.getElementById("session-list");
    if (!container) return;
    ensureSessionSearch();
    const list = sessions || [];
    const query = SESSION_QUERY;
    const filtered = query ? list.filter(function (s) {
        const label = String(s.title || ("对话 " + s.id)).toLowerCase();
        return label.indexOf(query) !== -1;
    }) : list;
    container.innerHTML = "";
    if (filtered.length === 0) {
        const empty = document.createElement("div");
        empty.className = "session-empty";
        empty.textContent = list.length ? "没有匹配的会话" : "暂无历史对话";
        container.appendChild(empty);
        return;
    }
    filtered.forEach(function (s) {
        const item = document.createElement("div");
        item.className = "session-item";
        item.dataset.id = s.id;

        const title = document.createElement("span");
        title.className = "session-title";
        title.textContent = s.title || `对话 ${s.id}`;
        title.title = s.title || "";   // 悬停看完整标题

        const rename = document.createElement("button");
        rename.className = "session-delete session-rename";
        rename.textContent = "✎";
        rename.title = "重命名会话";
        rename.setAttribute("aria-label", "重命名会话");
        rename.addEventListener("click", function (e) {
            e.stopPropagation();
            renameSession(s.id, s.title || `对话 ${s.id}`);
        });

        const exp = document.createElement("button");
        exp.className = "session-delete session-export";
        exp.textContent = "⇩";
        exp.title = "导出会话（Markdown）";
        exp.setAttribute("aria-label", "导出会话");
        exp.addEventListener("click", function (e) {
            e.stopPropagation();
            exportSession(s.id);
        });

        const del = document.createElement("button");
        del.className = "session-delete";
        del.textContent = "✕";
        del.title = "删除会话";
        del.addEventListener("click", function (e) {
            e.stopPropagation();       // 不触发行点击
            deleteSession(s.id);
        });

        item.appendChild(title);
        item.appendChild(exp);
        item.appendChild(rename);
        item.appendChild(del);
        item.addEventListener("click", function () {
            switchSession(s.id);
        });

        container.appendChild(item);
    });

    highlightSession(currentSessionId);
}

// 渲染历史会话列表
async function renderSessionList() {
    const container = document.getElementById("session-list");
    if (!container) return;

    let sessions = [];
    try {
        const data = await apiGet("/sessions");
        sessions = data.sessions || [];
    } catch (e) {
        console.error("加载会话列表失败：", e);
        return;
    }
    SESSION_CACHE = sessions;
    renderSessionItems(sessions);
}

// 切到某个历史会话：加载消息并渲染
async function switchSession(sessionId) {
    // 中断正在进行的生成，避免污染要切到的会话界面
    if (activeController) {
        activeController.abort();
        activeController = null;
    }
    sendBtn.disabled = false;
    sendBtn.textContent = "发送";

    currentSessionId = sessionId;
    setStoredSessionId(sessionId);   // 持久化，刷新后回到这个会话
    highlightSession(sessionId);

    chatMessages.innerHTML = "";
    welcomeMessage.style.display = "none";

    try {
        const data = await apiGet(`/sessions/${sessionId}/messages`);
        const messages = data.messages || [];
        messages.forEach(function (m, idx) {
            if (m.role === "user" || m.role === "assistant") {
                const div = addMessage(m.role, m.content, false);
                if (m.role === "assistant") {
                    // 历史回答也要有 👍/👎 和引用角标（之前刷新后这些会丢）
                    const prevUser = messages.slice(0, idx).reverse()
                        .find(function (x) { return x.role === "user"; });
                    addFeedback(div, prevUser ? prevUser.content : "", m.content);
                    const contentEl = div.querySelector(".message-content");
                    if (contentEl) {
                        renderMarkdownContent(contentEl, m.content);
                        decorateCitations(contentEl, div);
                    }
                    addMessageActions(div, m.content);
                    // 恢复「参考知识片段」来源块
                    if (m.sources && m.sources.length) {
                        const slot = document.createElement("div");
                        renderSources(slot, m.sources);
                        div.appendChild(slot);
                    }
                }
            }
        });
        // 渲染完统一滚到底
        if (chatMessages.lastElementChild) {
            chatMessages.lastElementChild.scrollIntoView({ block: "end" });
        }
    } catch (e) {
        console.error("加载会话消息失败：", e);
    }
}

// 删除会话：如果删的是当前会话，重置界面
async function deleteSession(sessionId) {
    try {
        await apiDelete(`/sessions/${sessionId}`);
        if (currentSessionId === sessionId) {
            newChat();   // 内部会清掉持久化
        }
        await renderSessionList();
    } catch (e) {
        console.error("删除会话失败：", e);
        alert("删除失败：" + e.message);
    }
}

// 加载历史会话列表（页面初始化时调用）
async function loadSessions() {
    await loadFeedback();   // 先知道哪些回答已点过赞/踩，再渲染历史
    await renderSessionList();
    // 刷新后自动续上上次的会话：有持久化 id 就恢复它的消息
    if (currentSessionId !== null) {
        await switchSession(currentSessionId);
    }
}

// 事件绑定
sendBtn.addEventListener("click", sendMessage);
if (newChatBtn) newChatBtn.addEventListener("click", newChat);
if (stopBtn) stopBtn.addEventListener("click", function () {
    if (activeController) activeController.abort();
});

questionInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
    }
});

// 加载未读通知：有 → 顶部通知条，点击跳转通知中心
async function loadNotifications() {
    const bar = document.getElementById("notification-bar");
    if (!bar) return;
    try {
        const data = await (await fetch(API_BASE + "/notifications")).json();
        if (!data.unread) return;
        bar.textContent = "有 " + data.unread + " 条新通知（定时研究 / 行业简报 / Agent 写操作）· 点击查看通知中心 →";
        bar.style.display = "";
        bar.style.cursor = "pointer";
        bar.addEventListener("click", function () {
            window.location.href = "notifications.html";
        });
    } catch (e) { /* 通知失败不影响主流程 */ }
}

// 当前模型信息（GET /llm/info）：显示在顶部，替代写死的 "Qwen3:8B"
async function loadLlmInfo() {
    const el = document.getElementById("llm-model");
    if (!el) return;
    try {
        const info = await (await fetch(API_BASE + "/llm/info")).json();
        const name = info.model || "未知模型";
        const provider = info.provider ? " · " + info.provider : "";
        el.textContent = name + provider;
        el.title = "provider: " + (info.provider || "") + " · base: " + (info.base_url || "");
    } catch (e) { el.textContent = "模型信息不可用"; }
}

// 页面加载时拉一次历史会话列表
loadSessions();
loadNotifications();
loadLlmInfo();
loadFeedback();
loadChatSpaces();
