// ReAct Agent 页：调 POST /agent，展示答案与 steps 轨迹

const agentQ = document.getElementById("agent-q");
const agentRun = document.getElementById("agent-run");
const agentWithPlan = document.getElementById("agent-with-plan");
const agentCollab = document.getElementById("agent-collab");
const agentCollabParallel = document.getElementById("agent-collab-parallel");
const AGENT_DELEGATE_STATUS = {
    timeout: "超时", error: "失败", max_steps: "步数用尽",
};
const agentRole = document.getElementById("agent-role");
const agentSpace = document.getElementById("agent-space");
const AGENT_ROLE_NAMES = {
    general: "通用助手", tutor: "学习导师", researcher: "技术研究",
    coder: "编程开发", knowledge: "知识管理", web_reader: "网页阅读",
    multi: "多 Agent 协作",
};
const agentMemory = document.getElementById("agent-memory");
const agentNewSession = document.getElementById("agent-new-session");
const agentSessionMsg = document.getElementById("agent-session-msg");
const agentMsg = document.getElementById("agent-msg");
const agentAnswer = document.getElementById("agent-answer");
const agentSteps = document.getElementById("agent-steps");
const agentPending = document.getElementById("agent-pending");
const agentRuns = document.getElementById("agent-runs");
const agentRunsMsg = document.getElementById("agent-runs-msg");
const agentStats = document.getElementById("agent-stats");

// 多轮对话：Agent 页复用 /sessions 存储上下文；首次提问自动创建会话
let agentSessionId = null;
// 当前已在步骤区展示的待确认审批 id（待确认列表里避免重复显示）
let agentActiveApprovalId = null;

function updateSessionHint() {
    if (!agentSessionMsg) return;
    if (agentMemory && !agentMemory.checked) {
        agentSessionMsg.textContent = "当前：独立提问（不带上下文，也不保存）";
    } else if (agentSessionId !== null) {
        agentSessionMsg.textContent = "当前会话 #" + agentSessionId + "（下一条会带上之前的问答）";
    } else {
        agentSessionMsg.textContent = "当前：新对话（下一条会自动创建会话）";
    }
}

function setAgentMsg(text, kind) {
    agentMsg.textContent = text || "";
    agentMsg.className = "msg" + (kind ? " " + kind : "");
}

// 知识空间：Agent 的 search_kb 可按空间过滤（"" = 全部，0 = 未分组，N = 空间 id）
let AGENT_SPACES = [];
let AGENT_UNGROUPED = 0;
const AGENT_SPACE_KEY = "mkai_agent_space";

function currentSpaceId() {
    if (!agentSpace || agentSpace.value === "") return null;
    return Number(agentSpace.value);
}

if (agentSpace) {
    agentSpace.addEventListener("change", function () {
        try { localStorage.setItem(AGENT_SPACE_KEY, agentSpace.value); } catch (e) {}
    });
}

async function loadAgentSpaces() {
    try {
        const data = await apiGet("/spaces");
        AGENT_SPACES = data.spaces || [];
        AGENT_UNGROUPED = data.ungrouped || 0;
    } catch (error) {
        AGENT_SPACES = [];
        AGENT_UNGROUPED = 0;
    }
    if (!agentSpace) return;
    let prev = agentSpace.value;
    if (!prev) {
        try { prev = localStorage.getItem(AGENT_SPACE_KEY) || ""; } catch (e) { prev = ""; }
    }
    agentSpace.innerHTML = "";
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "检索空间：全部知识";
    agentSpace.appendChild(allOpt);
    const ungroupedOpt = document.createElement("option");
    ungroupedOpt.value = "0";
    ungroupedOpt.textContent = "检索空间：未分组 (" + AGENT_UNGROUPED + ")";
    agentSpace.appendChild(ungroupedOpt);
    AGENT_SPACES.forEach(function (item) {
        const opt = document.createElement("option");
        opt.value = String(item.id);
        opt.textContent = "检索空间：" + item.name + " (" + (item.document_count || 0) + ")";
        agentSpace.appendChild(opt);
    });
    // 保持之前的选择（若空间已被删除则回退到全部）
    if (prev && [...agentSpace.options].some(function (o) { return o.value === prev; })) {
        agentSpace.value = prev;
    } else {
        agentSpace.value = "";
    }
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
    } else if (step.type === "plan") {
        tag.textContent = step.mode === "collab"
            ? (step.parallel ? "协作计划（并行）" : "协作计划")
            : "执行计划";
        box.appendChild(tag);
        const ol = document.createElement("ol");
        ol.style.cssText = "margin:8px 0 0 18px;padding:0;line-height:1.7;";
        (step.steps || []).forEach(function (item) {
            const li = document.createElement("li");
            li.textContent = item;
            ol.appendChild(li);
        });
        box.appendChild(ol);
    } else if (step.type === "delegate") {
        tag.textContent = "子 Agent · " + (step.role_label || step.role || "");
        box.appendChild(tag);
        const task = document.createElement("div");
        task.innerHTML = '<span class="k">子任务：</span>';
        task.appendChild(document.createTextNode(step.task || ""));
        box.appendChild(task);
        const ans = document.createElement("pre");
        ans.textContent = "结果：" + (step.answer || "（无）");
        box.appendChild(ans);
        if (step.tools && step.tools.length) {
            const tools = document.createElement("div");
            tools.className = "msg";
            tools.textContent = "调用工具：" + step.tools.join("、")
                + (step.approved === false ? "（已拒绝）" : "");
            box.appendChild(tools);
        }
        if (step.status && step.status !== "ok") {
            const st = document.createElement("div");
            st.className = "msg";
            st.textContent = "状态：" + (AGENT_DELEGATE_STATUS[step.status] || step.status)
                + (step.error ? "（" + step.error + "）" : "");
            box.appendChild(st);
        }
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
    } else if (step.type === "approval_required") {
        tag.textContent = "需要确认：工具 " + (step.tool || "")
            + (step.role_label ? "（子 Agent：" + step.role_label + "）" : "");
        box.appendChild(tag);
        if (step.preview) {
            const preview = document.createElement("div");
            preview.innerHTML = '<span class="k">操作预览：</span>';
            preview.appendChild(document.createTextNode(step.preview));
            box.appendChild(preview);
        }
        const input = document.createElement("div");
        input.innerHTML = '<span class="k">参数：</span>';
        input.appendChild(document.createTextNode(step.input || ""));
        box.appendChild(input);
    } else if (step.type === "tool_rejected") {
        tag.textContent = "已拒绝工具 " + (step.tool || "");
        box.appendChild(tag);
    } else if (step.type === "conflict_signal") {
        tag.textContent = "冲突信号（确定性检测）";
        box.appendChild(tag);
        (step.signals || []).forEach(function (sig) {
            const line = document.createElement("div");
            line.className = "msg";
            line.textContent = "· [" + (sig.type || "") + "] " + (sig.detail || "");
            box.appendChild(line);
        });
    } else {
        tag.textContent = step.type || "step";
        box.appendChild(tag);
    }
    return box;
}

function renderSteps(container, steps) {
    const title = document.createElement("div");
    title.className = "steps-title";
    title.textContent = "思考轨迹（" + (steps || []).length + " 步）";
    container.appendChild(title);
    (steps || []).forEach(function (step) {
        container.appendChild(renderStep(step));
    });
}

const AGENT_RUNS_PAGE = 10;
let agentRunsOffset = 0;

function renderAgentRunItem(run) {
    const item = document.createElement("div");
    item.className = "step";
    item.style.cursor = "pointer";
    const title = document.createElement("div");
    title.style.fontWeight = "600";
    title.textContent = "#" + run.id + " · " + (run.question || "");
    const meta = document.createElement("div");
    meta.className = "msg";
    const time = (run.created_at || "").replace("T", " ").slice(0, 19);
    meta.textContent = "状态：" + (run.status || "ok")
        + (run.agent_role ? " · 角色：" + (AGENT_ROLE_NAMES[run.agent_role] || run.agent_role) : "")
        + " · " + (run.step_count || 0) + " 步"
        + (run.elapsed_ms != null ? " · " + run.elapsed_ms + " ms" : "")
        + (time ? " · " + time : "");
    item.appendChild(title);
    item.appendChild(meta);
    const actions = document.createElement("div");
    actions.style.cssText = "margin-top:6px;";
    const cont = document.createElement("button");
    cont.type = "button";
    cont.textContent = "继续执行";
    cont.style.cssText = "min-height:28px;padding:3px 10px;font-size:12px;";
    cont.addEventListener("click", function (event) {
        event.stopPropagation();
        continueAgentRun(run.id);
    });
    actions.appendChild(cont);
    item.appendChild(actions);
    item.addEventListener("click", function () { showAgentRun(run.id); });
    return item;
}

async function loadAgentRuns(reset) {
    if (!agentRuns) return;
    if (reset !== false) agentRunsOffset = 0;
    const moreBtn = document.getElementById("agent-runs-more");
    try {
        const statusEl = document.getElementById("agent-runs-status");
        const roleEl = document.getElementById("agent-runs-role");
        const status = statusEl ? statusEl.value : "";
        const role = roleEl ? roleEl.value : "";
        let query = "/agent/runs?limit=" + AGENT_RUNS_PAGE + "&offset=" + agentRunsOffset;
        if (status) query += "&status=" + encodeURIComponent(status);
        if (role) query += "&role=" + encodeURIComponent(role);
        const data = await apiGet(query);
        if (reset !== false) agentRuns.innerHTML = "";
        const runs = data.runs || [];
        const total = data.total || 0;
        if (!runs.length && agentRunsOffset === 0) {
            agentRunsMsg.textContent = (status || role)
                ? "没有符合筛选条件的运行记录。"
                : "还没有运行记录。运行一次 Agent 后会出现在这里。";
            if (moreBtn) moreBtn.hidden = true;
            return;
        }
        runs.forEach(function (run) { agentRuns.appendChild(renderAgentRunItem(run)); });
        agentRunsOffset += runs.length;
        agentRunsMsg.textContent = "共 " + total + " 条，已显示 " + agentRunsOffset + " 条"
            + (status || role ? "（已筛选）" : "");
        if (moreBtn) moreBtn.hidden = agentRunsOffset >= total;
        return;
    } catch (error) {
        agentRunsMsg.textContent = "加载运行历史失败：" + error.message;
        if (moreBtn) moreBtn.hidden = true;
    }
}

["agent-runs-status", "agent-runs-role"].forEach(function (id) {
    const el = document.getElementById(id);
    if (el) el.addEventListener("change", function () { loadAgentRuns(true); });
});
const agentRunsMore = document.getElementById("agent-runs-more");
if (agentRunsMore) agentRunsMore.addEventListener("click", function () { loadAgentRuns(false); });

async function loadAgentStats() {
    if (!agentStats) return;
    try {
        const s = await apiGet("/agent/runs/stats");
        if (!s.total) { agentStats.textContent = ""; return; }
        agentStats.textContent = "运行评估：共 " + s.total + " 次 · 成功率 "
            + Math.round((s.success_rate || 0) * 100) + "% · 平均 "
            + (s.avg_steps != null ? s.avg_steps : "—") + " 步 · 平均耗时 "
            + (s.avg_elapsed_ms != null ? (s.avg_elapsed_ms / 1000).toFixed(1) + " 秒" : "—");
    } catch (error) {
        agentStats.textContent = "";
    }
}

function renderPendingApprovals(items) {
    if (!agentPending) return;
    agentPending.innerHTML = "";
    if (!items.length) return;
    const title = document.createElement("div");
    title.className = "steps-title";
    title.style.marginTop = "24px";
    title.textContent = "待确认操作（" + items.length + " 条）";
    agentPending.appendChild(title);
    items.forEach(function (item) {
        const card = document.createElement("div");
        card.className = "step approval-card";
        card.style.cssText = "border-color:#f59e0b;background:#fffbeb;";

        const tag = document.createElement("span");
        tag.className = "tag";
        tag.textContent = "待确认 · #" + item.id;
        card.appendChild(tag);

        const head = document.createElement("div");
        head.style.cssText = "font-weight:600;margin-top:6px;";
        head.textContent = "Agent 想执行：" + (item.tool || "");
        card.appendChild(head);

        if (item.preview) {
            const preview = document.createElement("div");
            preview.style.cssText = "margin-top:6px;";
            preview.innerHTML = '<span class="k">操作预览：</span>';
            preview.appendChild(document.createTextNode(item.preview));
            card.appendChild(preview);
        }

        const meta = document.createElement("div");
        meta.className = "msg";
        meta.textContent = "创建时间：" + ((item.created_at || "").replace("T", " ").slice(0, 19) || "—")
            + (item.session_id ? " · 会话 #" + item.session_id : "");
        card.appendChild(meta);

        const details = document.createElement("details");
        details.style.cssText = "margin-top:6px;";
        const summary = document.createElement("summary");
        summary.className = "k";
        summary.textContent = "查看参数";
        details.appendChild(summary);
        const pre = document.createElement("pre");
        pre.textContent = JSON.stringify(item.args || {}, null, 2);
        details.appendChild(pre);
        card.appendChild(details);

        const actions = document.createElement("div");
        actions.style.cssText = "margin-top:10px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;";
        const allow = document.createElement("button");
        allow.type = "button";
        allow.textContent = "批准执行";
        allow.style.cssText = "min-height:30px;padding:4px 12px;font-size:13px;";
        const deny = document.createElement("button");
        deny.type = "button";
        deny.textContent = "拒绝";
        deny.style.cssText = "min-height:30px;padding:4px 12px;font-size:13px;";
        allow.addEventListener("click", function () { decideApproval(item.id, true); });
        deny.addEventListener("click", function () { decideApproval(item.id, false); });
        actions.appendChild(allow);
        actions.appendChild(deny);
        card.appendChild(actions);
        agentPending.appendChild(card);
    });
}

async function loadPendingApprovals() {
    if (!agentPending) return;
    try {
        const data = await apiGet("/agent/approvals?status=pending&limit=5");
        const items = (data.approvals || []).filter(function (item) {
            return item.id !== agentActiveApprovalId;
        });
        renderPendingApprovals(items);
    } catch (error) { /* 待确认列表加载失败不影响主流程 */ }
}

function showApprovalPrompt(data) {
    if (!data || data.status !== "pending_approval" || !data.approval_id) return false;
    agentActiveApprovalId = data.approval_id;
    const pending = data.pending || {};
    agentAnswer.style.display = "none";

    const card = document.createElement("div");
    card.className = "step approval-card";
    card.style.cssText = "border-color:#f59e0b;background:#fffbeb;";

    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = "等待确认";
    card.appendChild(tag);

    const title = document.createElement("div");
    title.style.cssText = "font-weight:600;margin-top:6px;";
    title.textContent = "Agent 想执行写操作：" + (pending.tool || "");
    card.appendChild(title);

    if (pending.preview) {
        const preview = document.createElement("div");
        preview.style.cssText = "margin-top:6px;";
        preview.innerHTML = '<span class="k">操作预览：</span>';
        preview.appendChild(document.createTextNode(pending.preview));
        card.appendChild(preview);
    }

    const details = document.createElement("details");
    details.style.cssText = "margin-top:6px;";
    const summary = document.createElement("summary");
    summary.className = "k";
    summary.textContent = "查看参数";
    details.appendChild(summary);
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(pending.args || {}, null, 2);
    details.appendChild(pre);
    card.appendChild(details);

    const actions = document.createElement("div");
    actions.style.cssText = "margin-top:10px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;";
    const allow = document.createElement("button");
    allow.type = "button";
    allow.textContent = "批准执行";
    allow.style.cssText = "min-height:30px;padding:4px 12px;font-size:13px;";
    const deny = document.createElement("button");
    deny.type = "button";
    deny.textContent = "拒绝";
    deny.style.cssText = "min-height:30px;padding:4px 12px;font-size:13px;";
    allow.addEventListener("click", function () { decideApproval(data.approval_id, true); });
    deny.addEventListener("click", function () { decideApproval(data.approval_id, false); });
    const tip = document.createElement("span");
    tip.className = "msg";
    tip.textContent = "确认前不会执行；拒绝后 Agent 会说明原因或给出替代方案。";
    actions.appendChild(allow);
    actions.appendChild(deny);
    actions.appendChild(tip);
    card.appendChild(actions);

    agentSteps.appendChild(card);
    return true;
}

async function decideApproval(approvalId, approved) {
    agentRun.disabled = true;
    setAgentMsg(approved ? "已允许执行，正在继续…" : "已拒绝执行，正在继续…");
    try {
        const data = await apiPost("/agent/approvals/" + approvalId, { approved: approved });
        agentSteps.innerHTML = "";
        renderSteps(agentSteps, data.steps || []);
        if (showApprovalPrompt(data)) {
            setAgentMsg("仍需确认另一个工具调用"
                + (data.role_label ? " · 角色：" + data.role_label : ""));
        } else {
            agentActiveApprovalId = null;
            agentAnswer.style.display = "";
            agentAnswer.textContent = data.answer || "（没有答案）";
            setAgentMsg((approved ? "已允许执行" : "已拒绝执行")
                + (data.role_label ? " · 角色：" + data.role_label : ""));
        }
        loadAgentRuns();
        loadAgentStats();
        loadPendingApprovals();
    } catch (error) {
        setAgentMsg("确认操作失败：" + error.message, "err");
    } finally {
        agentRun.disabled = false;
        agentRun.textContent = "运行";
    }
}

async function continueAgentRun(runId) {
    agentRun.disabled = true;
    agentRun.textContent = "继续中…";
    setAgentMsg("正在基于运行 #" + runId + " 继续执行…");
    agentAnswer.style.display = "none";
    agentSteps.innerHTML = "";

    try {
        const collabChecked = !!(agentCollab && agentCollab.checked);
        const body = {
            with_plan: !!(agentWithPlan && agentWithPlan.checked),
            role: agentRole ? agentRole.value : "auto",
            collaborate: collabChecked,
            collab_parallel: !!(collabChecked && agentCollabParallel && agentCollabParallel.checked),
        };
        const spaceId = currentSpaceId();
        if (spaceId !== null) body.space_id = spaceId;
        const data = await apiPost("/agent/runs/" + runId + "/continue", body);
        renderSteps(agentSteps, data.steps || []);
        if (showApprovalPrompt(data)) {
            setAgentMsg("等待确认工具调用" + (data.role_label ? " · 角色：" + data.role_label : ""));
        } else {
            agentActiveApprovalId = null;
            agentAnswer.style.display = "";
            agentAnswer.textContent = data.answer || "（没有答案）";
            setAgentMsg("已从运行 #" + runId + " 继续执行，新记录 #" + data.run_id
                + (data.role_label ? " · 角色：" + data.role_label : ""));
        }
        loadAgentRuns();
        loadAgentStats();
        loadPendingApprovals();
    } catch (error) {
        setAgentMsg("继续执行失败：" + error.message, "err");
    } finally {
        agentRun.disabled = false;
        agentRun.textContent = "运行";
    }
}

async function showAgentRun(runId) {
    try {
        const run = await apiGet("/agent/runs/" + runId);
        agentAnswer.style.display = "";
        agentAnswer.textContent = run.answer || "（没有答案）";
        agentSteps.innerHTML = "";
        renderSteps(agentSteps, run.steps || []);
        setAgentMsg("正在查看历史记录 #" + run.id + "：" + (run.question || "")
            + (run.agent_role ? " · 角色：" + (AGENT_ROLE_NAMES[run.agent_role] || run.agent_role) : ""));
    } catch (error) {
        setAgentMsg("加载运行记录失败：" + error.message, "err");
    }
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
        const collabChecked = !!(agentCollab && agentCollab.checked);
        const body = {
            question: question,
            with_plan: !!(agentWithPlan && agentWithPlan.checked),
            role: agentRole ? agentRole.value : "auto",
            collaborate: collabChecked,
            collab_parallel: !!(collabChecked && agentCollabParallel && agentCollabParallel.checked),
        };
        const spaceId = currentSpaceId();
        if (spaceId !== null) body.space_id = spaceId;
        if (!agentMemory || agentMemory.checked) {
            if (agentSessionId === null) {
                const created = await apiPost("/sessions", { title: question.slice(0, 40) });
                agentSessionId = created.id;
                updateSessionHint();
            }
            body.session_id = agentSessionId;
        }
        const data = await apiPost("/agent", body);
        renderSteps(agentSteps, data.steps || []);
        if (showApprovalPrompt(data)) {
            setAgentMsg("等待确认工具调用" + (data.role_label ? " · 角色：" + data.role_label : ""));
        } else {
            agentActiveApprovalId = null;
            agentAnswer.style.display = "";
            agentAnswer.textContent = data.answer || "（没有答案）";
            setAgentMsg(data.role_label ? "本次角色：" + data.role_label : "");
        }
        loadAgentRuns();
        loadAgentStats();
        loadPendingApprovals();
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
if (agentMemory) {
    agentMemory.addEventListener("change", updateSessionHint);
}
if (agentNewSession) {
    agentNewSession.addEventListener("click", function () {
        agentSessionId = null;
        agentAnswer.style.display = "none";
        agentSteps.innerHTML = "";
        setAgentMsg("已开始新对话。");
        updateSessionHint();
    });
}
updateSessionHint();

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

            const safeUrl = MKAI_HTML.safeHttpUrl(r.url);
            if (safeUrl) {
                const a = document.createElement("a");
                a.href = safeUrl;
                a.target = "_blank";
                a.rel = "noopener";
                a.textContent = "[" + (i + 1) + "] " + (r.title || r.url);
                a.style.cssText = "font-weight:600;color:#1d4ed8;text-decoration:none;";
                box.appendChild(a);
            } else {
                const title = document.createElement("div");
                title.style.cssText = "font-weight:600;";
                title.textContent = "[" + (i + 1) + "] " + (r.title || r.url || "");
                box.appendChild(title);
            }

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

loadAgentSpaces();
loadAgentRuns();
loadAgentStats();
loadPendingApprovals();
