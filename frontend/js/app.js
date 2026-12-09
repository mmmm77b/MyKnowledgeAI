// 问答页逻辑：多轮对话 + 流式渲染
// 依赖 api.js（提供 API_BASE），index.html 里先引 api.js 再引本文件。

const CHAT_STREAM_URL = API_BASE + "/chat/stream";

// 当前会话 id（null = 还没开始，第一次提问会自动创建）
let currentSessionId = null;

// 获取网页元素
const questionInput = document.getElementById("question-input");
const sendBtn = document.getElementById("send-btn");
const chatMessages = document.getElementById("chat-messages");
const welcomeMessage = document.querySelector(".welcome-message");
const newChatBtn = document.getElementById("new-chat-btn");

// 添加聊天消息
function addMessage(role, content) {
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
    messageDiv.scrollIntoView({ behavior: "smooth", block: "end" });
    return messageDiv;
}

// 渲染引用来源
function renderSources(container, sources) {
    container.innerHTML = "";
    if (!sources || sources.length === 0) return;

    const sourcesDiv = document.createElement("div");
    sourcesDiv.className = "sources";
    const sourceTitle = document.createElement("strong");
    sourceTitle.textContent = "📚 参考知识片段";
    sourcesDiv.appendChild(sourceTitle);

    sources.forEach(function (source, index) {
        const sourceItem = document.createElement("div");
        sourceItem.className = "source-item";
        sourceItem.textContent =
            `片段 ${index + 1}（相似度：${Number(source.score).toFixed(4)}）：${source.content}`;
        sourcesDiv.appendChild(sourceItem);
    });
    container.appendChild(sourcesDiv);
}

// 发送问题给后端（流式 + 多轮）
async function sendMessage() {
    const question = questionInput.value.trim();
    if (!question) { alert("请输入问题！"); return; }

    welcomeMessage.style.display = "none";
    addMessage("user", question);
    questionInput.value = "";
    sendBtn.disabled = true;
    sendBtn.textContent = "检索中...";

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
        }

        const response = await fetch(CHAT_STREAM_URL, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                question: question,
                top_k: 3,
                session_id: currentSessionId,   // 多轮：带上会话 id
            })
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
    } catch (error) {
        contentEl.textContent =
            (text ? text + "\n\n" : "") +
            "请求失败：" + error.message +
            "\n请检查 FastAPI 服务是否正常运行。";
        console.error("聊天请求错误：", error);
    } finally {
        sendBtn.disabled = false;
        sendBtn.textContent = "发送";
        questionInput.focus();
    }
}

// 新建对话：清空当前会话，重置界面
function newChat() {
    currentSessionId = null;
    chatMessages.innerHTML = "";
    welcomeMessage.style.display = "";
    questionInput.focus();
}

// 加载历史会话列表（简单展示，不做切换）
async function loadSessions() {
    try {
        const data = await apiGet("/sessions");
        // 只更新列表区（保留菜单项），简单起见这里不渲染复杂 UI
        console.log("会话数：", data.sessions.length);
    } catch (e) {
        console.error("加载会话失败：", e);
    }
}

// 事件绑定
sendBtn.addEventListener("click", sendMessage);
if (newChatBtn) newChatBtn.addEventListener("click", newChat);

questionInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
    }
});
