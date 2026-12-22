// 知识库语义搜索的元数据筛选参数构造（纯函数，可在 node:vm 中单测）
(function (root) {
    const FILTER_KEYS = ["tag", "source", "date_from", "date_to", "space_id"];

    function normalizeFilters(input) {
        const data = input || {};
        const out = {};
        FILTER_KEYS.forEach(function (key) {
            const value = String(data[key] == null ? "" : data[key]).trim();
            if (value) out[key] = value;
        });
        return out;
    }

    function buildSearchParams(input) {
        const data = input || {};
        const params = new URLSearchParams();
        params.set("query", String(data.query == null ? "" : data.query).trim());
        params.set("top_k", String(data.top_k || 5));
        const filters = normalizeFilters(data);
        FILTER_KEYS.forEach(function (key) {
            if (filters[key]) params.set(key, filters[key]);
        });
        return params.toString();
    }

    function hasActiveFilters(input) {
        return Object.keys(normalizeFilters(input)).length > 0;
    }

    function validateDateRange(input) {
        const data = input || {};
        const from = String(data.date_from || "").trim();
        const to = String(data.date_to || "").trim();
        if (from && to && from > to) return "开始日期不能晚于结束日期";
        return "";
    }

    function formatDate(date) {
        const y = date.getFullYear();
        const m = String(date.getMonth() + 1).padStart(2, "0");
        const d = String(date.getDate()).padStart(2, "0");
        return y + "-" + m + "-" + d;
    }

    // days<=0 表示不限时间（清空起止日期）；否则返回含今天在内最近 days 天
    function dateRangePreset(days, now) {
        // 不能用 now instanceof Date：vm 沙箱里跨 realm 的 Date 过不了 instanceof
        const base = (now && typeof now.getFullYear === "function") ? now : new Date();
        const end = new Date(base.getFullYear(), base.getMonth(), base.getDate());
        const count = Number(days || 0);
        if (!count || count <= 0) return { date_from: "", date_to: "" };
        const start = new Date(end.getTime());
        start.setDate(start.getDate() - (count - 1));
        return { date_from: formatDate(start), date_to: formatDate(end) };
    }

    // 从文档 source_url 提取去重后的来源域名（去掉 www.，忽略非法 URL）
    function sourceDomains(documents) {
        const seen = new Set();
        const out = [];
        (documents || []).forEach(function (doc) {
            const raw = String((doc && doc.source_url) || "").trim();
            if (!raw) return;
            try {
                const host = new URL(raw).hostname.toLowerCase().replace(/^www\./, "");
                if (host && !seen.has(host)) {
                    seen.add(host);
                    out.push(host);
                }
            } catch (error) { /* 非法 URL 忽略 */ }
        });
        return out.sort();
    }

    const api = {
        FILTER_KEYS: FILTER_KEYS,
        normalizeFilters: normalizeFilters,
        buildSearchParams: buildSearchParams,
        hasActiveFilters: hasActiveFilters,
        validateDateRange: validateDateRange,
        dateRangePreset: dateRangePreset,
        sourceDomains: sourceDomains,
    };
    if (typeof module !== "undefined" && module.exports) module.exports = api;
    root.MKAI_SEARCH_FILTERS = api;
})(typeof window !== "undefined" ? window : globalThis);
