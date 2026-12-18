// 公共 API 客户端 + 配置化基地址
//
// 之前每个页面都硬编码 "http://127.0.0.1:8000"，改端口/换设备要改三处。
// 现在统一在这里配。以后要换成局域网 IP 或域名，只改这一处（或 localStorage 覆盖）。
//
// 预留：API_BASE 可通过 URL 查询参数 ?api= 或 localStorage['mkai_api'] 覆盖，
//       方便手机/局域网调试，不用改代码。

const DEFAULT_API_BASE = (typeof window !== "undefined" && window.MKAI_API_BASE)
    || "http://127.0.0.1:8000";

function resolveApiBase() {
    // 1) 优先 localStorage 覆盖
    try {
        const saved = localStorage.getItem("mkai_api");
        if (saved) return saved;
    } catch (e) { /* 隐私模式下 localStorage 可能不可用 */ }
    // 2) 其次 URL 查询参数 ?api=
    const params = new URLSearchParams(window.location.search);
    const fromQuery = params.get("api");
    if (fromQuery) return fromQuery;
    // 3) 默认
    return DEFAULT_API_BASE;
}

const API_BASE = resolveApiBase();

// 通用 GET
async function apiGet(path) {
    const resp = await fetch(API_BASE + path);
    if (!resp.ok) {
        throw new Error(`请求失败（${resp.status}）：${path}`);
    }
    return resp.json();
}

// 通用 POST（JSON）
async function apiPost(path, body) {
    const resp = await fetch(API_BASE + path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
    });
    if (!resp.ok) {
        throw new Error(`请求失败（${resp.status}）：${path}`);
    }
    return resp.json();
}

// 通用 PUT
async function apiPut(path, body) {
    const resp = await fetch(API_BASE + path, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
    });
    if (!resp.ok) {
        throw new Error(`请求失败（${resp.status}）：${path}`);
    }
    return resp.json();
}

// 通用 DELETE
async function apiDelete(path) {
    const resp = await fetch(API_BASE + path, { method: "DELETE" });
    if (!resp.ok) {
        throw new Error(`请求失败（${resp.status}）：${path}`);
    }
    return resp.json();
}
