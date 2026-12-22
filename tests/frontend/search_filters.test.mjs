// search-filters.js 纯逻辑单测：语义搜索筛选参数构造与日期校验
import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SRC = fs.readFileSync(
    path.join(ROOT, "frontend", "js", "search-filters.js"), "utf8");

function load() {
    const ctx = { window: {}, URLSearchParams, URL, console };
    vm.createContext(ctx);
    vm.runInContext(SRC, ctx);
    return ctx.window.MKAI_SEARCH_FILTERS;
}

test("search-filters: 无筛选时只带 query 与 top_k", () => {
    const api = load();
    const params = new URLSearchParams(api.buildSearchParams({ query: " RAG 流程 " }));
    assert.equal(params.get("query"), "RAG 流程");
    assert.equal(params.get("top_k"), "5");
    assert.deepEqual([...params.keys()].sort(), ["query", "top_k"]);
    assert.equal(api.hasActiveFilters({ query: "RAG", tag: "  " }), false);
});

test("search-filters: 标签/来源/日期筛选全部拼进参数并去空格", () => {
    const api = load();
    const params = new URLSearchParams(api.buildSearchParams({
        query: "检索",
        top_k: 3,
        tag: " RAG ",
        source: " qbitai.com ",
        date_from: "2026-12-01",
        date_to: "2026-12-22",
    }));
    assert.equal(params.get("query"), "检索");
    assert.equal(params.get("top_k"), "3");
    assert.equal(params.get("tag"), "RAG");
    assert.equal(params.get("source"), "qbitai.com");
    assert.equal(params.get("date_from"), "2026-12-01");
    assert.equal(params.get("date_to"), "2026-12-22");
    assert.equal(api.hasActiveFilters({ tag: "RAG" }), true);
    assert.deepEqual({ ...api.normalizeFilters({ tag: " RAG ", source: "", date_to: "2026-12-22" }) },
        { tag: "RAG", date_to: "2026-12-22" });
});

test("search-filters: 快捷日期预设", () => {
    const api = load();
    const now = new Date(2026, 11, 22);  // 2026-12-22（本地时间）
    assert.deepEqual({ ...api.dateRangePreset(7, now) },
        { date_from: "2026-12-16", date_to: "2026-12-22" });
    assert.deepEqual({ ...api.dateRangePreset(30, now) },
        { date_from: "2026-11-23", date_to: "2026-12-22" });
    assert.deepEqual({ ...api.dateRangePreset(0, now) },
        { date_from: "", date_to: "" });
    assert.deepEqual({ ...api.dateRangePreset(-3, now) },
        { date_from: "", date_to: "" });
});

test("search-filters: 来源域名去重排序并忽略非法 URL", () => {
    const api = load();
    const docs = [
        { source_url: "https://www.qbitai.com/post/1" },
        { source_url: "https://qbitai.com/post/2" },
        { source_url: "http://arxiv.org/abs/1" },
        { source_url: "not a url" },
        { source_url: "" },
        { source_url: null },
        { source_url: "https://QbitAI.com/post/3" },
    ];
    assert.deepEqual([...api.sourceDomains(docs)], ["arxiv.org", "qbitai.com"]);
    assert.deepEqual([...api.sourceDomains(null)], []);
});

test("search-filters: 日期范围校验", () => {
    const api = load();
    assert.equal(api.validateDateRange({ date_from: "2026-12-10", date_to: "2026-12-01" }),
        "开始日期不能晚于结束日期");
    assert.equal(api.validateDateRange({ date_from: "2026-12-01", date_to: "2026-12-01" }), "");
    assert.equal(api.validateDateRange({ date_from: "2026-12-01" }), "");
    assert.equal(api.validateDateRange({}), "");
});

test("search-filters: 知识空间 space_id 拼进参数并支持 0（未分组）", () => {
    const api = load();
    const params = new URLSearchParams(api.buildSearchParams({
        query: "RAG",
        space_id: " 7 ",
    }));
    assert.equal(params.get("space_id"), "7");
    assert.equal(api.hasActiveFilters({ space_id: "7" }), true);

    const zero = new URLSearchParams(api.buildSearchParams({ query: "RAG", space_id: "0" }));
    assert.equal(zero.get("space_id"), "0");
    assert.equal(api.hasActiveFilters({ space_id: 0 }), true);
    assert.equal(api.hasActiveFilters({ space_id: "" }), false);
    assert.deepEqual({ ...api.normalizeFilters({ space_id: 0, tag: "" }) }, { space_id: "0" });
});
