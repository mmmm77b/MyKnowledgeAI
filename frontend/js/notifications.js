// 通知中心页：列表 / 只看未读 / 标为已读 / 全部已读 / 清空已读 / 删除
const notifList = document.getElementById("notif-list");
const notifMsg = document.getElementById("notif-msg");
const notifSummary = document.getElementById("notif-summary");
const notifUnreadOnly = document.getElementById("notif-unread-only");
const notifReadAll = document.getElementById("notif-read-all");
const notifClearRead = document.getElementById("notif-clear-read");

function notifyUnreadChanged() {
    window.dispatchEvent(new CustomEvent("mkai-notifications-changed"));
}

function setNotifMsg(text, kind) {
    if (!notifMsg) return;
    notifMsg.textContent = text || "";
    notifMsg.className = "msg" + (kind ? " " + kind : "");
}

function fmtNotifTime(value) {
    if (!value) return "";
    return String(value).replace("T", " ").slice(0, 19);
}

function renderNotificationItem(n) {
    const box = document.createElement("div");
    box.className = "notif-item" + (n.read ? "" : " unread");

    const head = document.createElement("div");
    head.className = "head";
    if (!n.read) {
        const dot = document.createElement("span");
        dot.className = "dot";
        dot.setAttribute("aria-hidden", "true");
        head.appendChild(dot);
    }
    const state = document.createElement("span");
    state.className = "state";
    state.textContent = n.read ? "已读" : "未读";
    head.appendChild(state);
    box.appendChild(head);

    const text = document.createElement("div");
    text.className = "text";
    text.textContent = n.text || "";
    box.appendChild(text);

    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = "时间：" + (fmtNotifTime(n.created_at) || "—");
    box.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "actions";
    if (!n.read) {
        const readBtn = document.createElement("button");
        readBtn.type = "button";
        readBtn.textContent = "标为已读";
        readBtn.addEventListener("click", function () { markOneRead(n.id); });
        actions.appendChild(readBtn);
    }
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.textContent = "删除";
    delBtn.addEventListener("click", function () { deleteOne(n.id); });
    actions.appendChild(delBtn);
    box.appendChild(actions);

    return box;
}

async function loadNotifications() {
    if (!notifList) return;
    const unreadOnly = !!(notifUnreadOnly && notifUnreadOnly.checked);
    try {
        const data = await apiGet("/notifications" + (unreadOnly ? "?unread_only=true" : ""));
        const items = data.notifications || [];
        if (notifSummary) {
            notifSummary.textContent = (unreadOnly ? "未读 " + items.length + " 条" : "共 " + items.length + " 条")
                + " · 未读 " + (data.unread || 0) + " 条";
        }
        notifList.innerHTML = "";
        if (!items.length) {
            const empty = document.createElement("div");
            empty.className = "empty";
            empty.textContent = unreadOnly ? "没有未读通知。" : "还没有通知。定时研究、行业简报或 Agent 写操作完成后会出现在这里。";
            notifList.appendChild(empty);
            return;
        }
        items.forEach(function (n) {
            notifList.appendChild(renderNotificationItem(n));
        });
    } catch (error) {
        setNotifMsg("加载通知失败：" + error.message, "err");
    }
}

async function markOneRead(nid) {
    try {
        await apiPost("/notifications/" + nid + "/read", {});
        setNotifMsg("已标为已读");
        await loadNotifications();
        notifyUnreadChanged();
    } catch (error) {
        setNotifMsg("标记已读失败：" + error.message, "err");
    }
}

async function deleteOne(nid) {
    try {
        await apiDelete("/notifications/" + nid);
        setNotifMsg("已删除通知");
        await loadNotifications();
        notifyUnreadChanged();
    } catch (error) {
        setNotifMsg("删除通知失败：" + error.message, "err");
    }
}

async function markAllRead() {
    try {
        await apiPost("/notifications/read-all", {});
        setNotifMsg("已全部标为已读");
        await loadNotifications();
        notifyUnreadChanged();
    } catch (error) {
        setNotifMsg("全部标为已读失败：" + error.message, "err");
    }
}

async function clearRead() {
    try {
        const data = await apiDelete("/notifications/read");
        setNotifMsg("已清空 " + (data.deleted || 0) + " 条已读通知");
        await loadNotifications();
        notifyUnreadChanged();
    } catch (error) {
        setNotifMsg("清空已读失败：" + error.message, "err");
    }
}

if (notifUnreadOnly) {
    notifUnreadOnly.addEventListener("change", loadNotifications);
}
if (notifReadAll) {
    notifReadAll.addEventListener("click", markAllRead);
}
if (notifClearRead) {
    notifClearRead.addEventListener("click", clearRead);
}

loadNotifications();
