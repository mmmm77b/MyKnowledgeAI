// 后端 API 地址
const API_BASE = "http://127.0.0.1:8000";
const CHAT_STREAM_URL = API_BASE + "/chat/stream";

// 获取网页元素
const questionInput = document.getElementById("question-input");
const sendBtn = document.getElementById("send-btn");
const chatMessages = document.getElementById("chat-messages");
const welcomeMessage = document.querySelector(".welcome-message");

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

    // 自动滚动到最新消息
    messageDiv.scrollIntoView({
        behavior: "smooth",
        block: "end"
    });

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


// 发送问题给后端（流式：边生成边显示）
async function sendMessage() {
    const question = questionInput.value.trim();

    // 检查输入是否为空
    if (!question) {
        alert("请输入问题！");
        return;
    }

    // 隐藏欢迎页面
    welcomeMessage.style.display = "none";

    // 显示用户问题
    addMessage("user", question);

    // 清空输入框
    questionInput.value = "";

    // 禁用按钮，避免重复发送
    sendBtn.disabled = true;
    sendBtn.textContent = "检索中...";

    // 先建一个空气泡，后面往里逐字填
    const answerMessage = addMessage("ai", "");
    const contentEl = answerMessage.querySelector(".message-content");
    const sourcesSlot = document.createElement("div");
    answerMessage.appendChild(sourcesSlot);

    const startedAt = performance.now();
    let firstTokenAt = null;
    let text = "";

    try {
        const response = await fetch(CHAT_STREAM_URL, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                question: question,
                top_k: 3
            })
        });

        if (!response.ok || !response.body) {
            throw new Error(`请求失败，状态码：${response.status}`);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });

            // SSE 以空行分隔事件；最后一段可能不完整，留到下一轮
            const chunks = buffer.split("\n\n");
            buffer = chunks.pop();

            for (const chunk of chunks) {
                const line = chunk.trim();
                if (!line.startsWith("data:")) continue;

                let event;
                try {
                    event = JSON.parse(line.slice(5).trim());
                } catch (error) {
                    continue;
                }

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

        if (!text) {
            contentEl.textContent = "（没有生成内容）";
        }
    } catch (error) {
        contentEl.textContent =
            (text ? text + "\n\n" : "") +
            "请求失败：" + error.message +
            "\n请检查 FastAPI 服务是否正常运行。";

        console.error("聊天请求错误：", error);

    } finally {
        // 恢复发送按钮
        sendBtn.disabled = false;
        sendBtn.textContent = "发送";

        questionInput.focus();
    }
}


// 点击发送按钮
sendBtn.addEventListener("click", sendMessage);


// 按 Enter 发送，Shift + Enter 换行
questionInput.addEventListener("keydown", function(event) {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
    }
});
