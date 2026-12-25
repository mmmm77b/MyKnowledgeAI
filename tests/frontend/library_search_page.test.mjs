import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "library.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "library.js"), "utf8");

test("library.html: 状态筛选、分页容器与 library.js?v=73", () => {
    assert.match(html, /id="status-filter"/);
    assert.match(html, /<option value="active">已收录<\/option>/);
    assert.match(html, /<option value="pending">待分类<\/option>/);
    assert.match(html, /<option value="skipped">已跳过<\/option>/);
    assert.match(html, /id="list-footer"/);
    assert.match(html, /id="load-more"/);
    assert.match(html, /src="js\/library\.js\?v=73"/);
});

test("library.js: 搜索/筛选走服务端参数与分页加载更多", () => {
    assert.match(js, /const PAGE_LIMIT = 50;/);
    assert.match(js, /function documentsQuery\(offset\)/);
    assert.match(js, /params\.set\("q", keyword\)/);
    assert.match(js, /params\.set\("status", ACTIVE_STATUS\)/);
    assert.match(js, /params\.set\("tag", ACTIVE_TAG\)/);
    assert.match(js, /params\.set\("limit", String\(PAGE_LIMIT\)\)/);
    assert.match(js, /params\.set\("offset", String\(offset\)\)/);
    assert.match(js, /fetch\(API \+ "\/documents" \+ documentsQuery\(offset\)\)/);
    assert.match(js, /loadMoreBtn\.addEventListener\("click", function \(\) \{ load\(true\); \}\)/);
    assert.match(js, /SEARCH_TIMER = setTimeout\(function \(\) \{ load\(\); \}, 300\)/);
    assert.match(js, /function renderFooter\(\)/);
    assert.match(js, /已显示 " \+ DOCS\.length \+ " \/ 共 " \+ TOTAL_DOCS \+ " 篇"/);
    assert.match(js, /load\(false, true\)/);
});
