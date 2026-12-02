// 后端 API 地址
const API_URL = "http://127.0.0.1:8000/chat";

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


// 发送问题给后端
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
    sendBtn.textContent = "思考中...";

    // 添加加载提示
    const loadingMessage = addMessage("ai", "正在检索知识库并生成回答，请稍候...");

    try {
        // 调用 FastAPI
        const response = await fetch(API_URL, {
            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                question: question,
                top_k: 3
            })
        });

        if (!response.ok) {
            throw new Error(`请求失败，状态码：${response.status}`);
        }

        const data = await response.json();

        // 删除加载提示
        loadingMessage.remove();

        // 显示 AI 回答
        const answerMessage = addMessage("ai", data.answer);

        // 显示知识来源
        if (data.sources && data.sources.length > 0) {
            const sourcesDiv = document.createElement("div");
            sourcesDiv.className = "sources";

            const sourceTitle = document.createElement("strong");
            sourceTitle.textContent = "📚 参考知识片段";

            sourcesDiv.appendChild(sourceTitle);

            data.sources.forEach((source, index) => {
                const sourceItem = document.createElement("div");
                sourceItem.className = "source-item";

                sourceItem.textContent =
                    `片段 ${index + 1}（相似度：${Number(source.score).toFixed(4)}）：${source.content}`;

                sourcesDiv.appendChild(sourceItem);
            });

            answerMessage.appendChild(sourcesDiv);
        }

    } catch (error) {
        // 删除加载提示
        loadingMessage.remove();

        addMessage(
            "ai",
            "请求失败：" + error.message +
            "\n请检查 FastAPI 服务是否正常运行。"
        );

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
