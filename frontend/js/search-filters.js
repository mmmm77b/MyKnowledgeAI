// 知识库语义搜索的元数据筛选参数构造（纯函数，可在 node:vm 中单测）
(function (root) {
    const FILTER_KEYS = ["tag", "source", "date_from", "date_to"];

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

    const api = {
        FILTER_KEYS: FILTER_KEYS,
        normalizeFilters: normalizeFilters,
        buildSearchParams: buildSearchParams,
        hasActiveFilters: hasActiveFilters,
        validateDateRange: validateDateRange,
    };
    if (typeof module !== "undefined" && module.exports) module.exports = api;
    root.MKAI_SEARCH_FILTERS = api;
})(typeof window !== "undefined" ? window : globalThis);
