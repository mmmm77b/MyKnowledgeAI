// ReAct Agent 页：调 POST /agent，展示答案与 steps 轨迹

const agentQ = document.getElementById("agent-q");
const agentRun = document.getElementById("agent-run");
const agentMsg = document.getElementById("agent-msg");
const agentAnswer = document.getElementById("agent-answer");
const agentSteps = document.getElementById("agent-steps");

function setAgentMsg(text, kind) {
    agentMsg.textContent = text || "";
    agentMsg.className = "msg" + (kind ? " " + kind : "");
}

function renderStep(step) {
    const box = document.createElement("div");
    box.className = "step";

    const tag = document.createElement("span");
    tag.className = "tag";

    if (step.type === "tool") {
        tag.textContent = "工具 " + step.tool;
        box.appendChild(tag);

        const input = document.createElement("div");
        input.innerHTML = '<span class="k">输入：</span>';
        input.appendChild(document.createTextNode(step.input || ""));
        box.appendChild(input);

        const obs = document.createElement("pre");
        obs.textContent = "观察：" + (step.observation || "");
        box.appendChild(obs);
    } else if (step.type === "final") {
        tag.textContent = "最终答案";
        box.appendChild(tag);
    } else if (step.type === "retry") {
        tag.textContent = "格式不对，重试";
        box.appendChild(tag);
        const pre = document.createElement("pre");
        pre.textContent = step.raw || "";
        box.appendChild(pre);
    } else if (step.type === "bad_tool") {
        tag.textContent = "未知工具 " + (step.tool || "");
        box.appendChild(tag);
    } else {
        tag.textContent = step.type || "step";
        box.appendChild(tag);
    }
    return box;
}

async function runAgent() {
    const question = agentQ.value.trim();
    if (!question) { alert("请输入问题"); return; }

    agentRun.disabled = true;
    agentRun.textContent = "运行中…";
    setAgentMsg("Agent 正在思考（多步推理，可能要十几秒）…");
    agentAnswer.style.display = "none";
    agentSteps.innerHTML = "";

    try {
        const data = await apiPost("/agent", { question: question });
        agentAnswer.style.display = "";
        agentAnswer.textContent = data.answer || "（没有答案）";

        const title = document.createElement("div");
        title.className = "steps-title";
        title.textContent = "思考轨迹（" + (data.steps || []).length + " 步）";
        agentSteps.appendChild(title);

        (data.steps || []).forEach(function (step) {
            agentSteps.appendChild(renderStep(step));
        });

        setAgentMsg("");
    } catch (error) {
        setAgentMsg("失败：" + error.message, "err");
    } finally {
        agentRun.disabled = false;
        agentRun.textContent = "运行";
    }
}

agentRun.addEventListener("click", runAgent);
agentQ.addEventListener("keydown", function (event) {
    if (event.key === "Enter") { event.preventDefault(); runAgent(); }
});

// ===== 联网搜索（GET /web/search）=====
const webQ = document.getElementById("web-q");
const webRun = document.getElementById("web-run");
const webMsg = document.getElementById("web-msg");
const webResults = document.getElementById("web-results");

function setWebMsg(text, kind) {
    webMsg.textContent = text || "";
    webMsg.className = "msg" + (kind ? " " + kind : "");
}

async function runWebSearch() {
    const q = webQ.value.trim();
    if (!q) { setWebMsg("请输入搜索词", "err"); return; }
    webRun.disabled = true;
    webRun.textContent = "搜索中…";
    setWebMsg("搜索中…");
    webResults.innerHTML = "";
    try {
        const data = await apiGet("/web/search?q=" + encodeURIComponent(q) + "&top_k=5");
        const items = data.results || [];
        setWebMsg(items.length ? ("共 " + items.length + " 条结果") : "没有搜到结果（或网络不通）");
        items.forEach(function (r, i) {
            const box = document.createElement("div");
            box.className = "step";

            const a = document.createElement("a");
            a.href = r.url;
            a.target = "_blank";
            a.rel = "noopener";
            a.textContent = "[" + (i + 1) + "] " + (r.title || r.url);
            a.style.cssText = "font-weight:600;color:#1d4ed8;text-decoration:none;";
            box.appendChild(a);

            const sn = document.createElement("div");
            sn.textContent = r.snippet || "";
            sn.style.cssText = "color:#656d76;margin-top:4px;";
            box.appendChild(sn);

            webResults.appendChild(box);
        });
    } catch (error) {
        setWebMsg("搜索失败：" + error.message, "err");
    } finally {
        webRun.disabled = false;
        webRun.textContent = "搜索";
    }
}

webRun.addEventListener("click", runWebSearch);
webQ.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); runWebSearch(); }
});

// 显示当前 Agent 用哪种调用模式（function calling 优先，不支持则回退文本 ReAct）
(async function showAgentMode() {
    const el = document.getElementById("agent-mode");
    if (!el) return;
    try {
        const info = await (await fetch(API_BASE + "/llm/info")).json();
        el.textContent = info.tools
            ? "⚡ 当前模型支持 function calling：优先用原生工具调用，不支持时自动回退文本 ReAct。"
            : "📝 当前模型未标记支持 function calling：自动回退文本 ReAct 解析。";
    } catch (e) { /* 不影响主流程 */ }
})();
