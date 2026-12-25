// 知识库批量操作静态回归：工具栏控件、勾选、批量移动/删除调用 /documents/bulk。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const libraryHtml = fs.readFileSync(path.join(FRONTEND, "library.html"), "utf8");
const libraryJs = fs.readFileSync(path.join(FRONTEND, "js", "library.js"), "utf8");

test("library.html: 含批量操作工具条与升级后的 library.js?v=64", () => {
    assert.match(libraryHtml, /<div class="toolbar" id="bulk-bar" aria-label="批量操作文档">/);
    assert.match(libraryHtml, /<input id="bulk-select-all" type="checkbox">/);
    assert.match(libraryHtml, /<span id="bulk-count" class="msg"[^>]*>已选 0 篇<\/span>/);
    assert.match(libraryHtml, /<select id="bulk-space"/);
    assert.match(libraryHtml, /<button id="bulk-move" type="button">批量移动<\/button>/);
    assert.match(libraryHtml, /<button id="bulk-delete" type="button">批量删除<\/button>/);
    assert.match(libraryHtml, /<script src="js\/library\.js\?v=64"><\/script>/);
});

test("library.js: 文档卡片带复选框，勾选不触发展开详情", () => {
    assert.match(libraryJs, /selectBox\.type = "checkbox";/);
    assert.match(libraryJs, /selectBox\.className = "doc-select";/);
    assert.match(libraryJs, /selectBox\.checked = SELECTED\.has\(doc\.id\);/);
    assert.match(libraryJs, /selectBox\.addEventListener\("click", function \(e\) \{ e\.stopPropagation\(\); \}\);/);
    assert.match(libraryJs, /if \(selectBox\.checked\) SELECTED\.add\(doc\.id\);/);
});

test("library.js: 全选当前列表只针对筛选后可见文档", () => {
    assert.match(libraryJs, /VISIBLE_DOCS = visible;/);
    assert.match(libraryJs, /VISIBLE_DOCS\.forEach\(function \(doc\) \{/);
    assert.match(libraryJs, /selectAll\.indeterminate = selectedVisible > 0 && selectedVisible < visibleIds\.length;/);
});

test("library.js: 批量移动/删除调用 POST /documents/bulk 并携带 action", () => {
    assert.match(libraryJs, /fetch\(API \+ "\/documents\/bulk", \{/);
    assert.match(libraryJs, /action: "move_space", space_id: target/);
    assert.match(libraryJs, /action: "delete"/);
    assert.match(libraryJs, /批量移动失败：/);
    assert.match(libraryJs, /批量删除失败：/);
    assert.match(libraryJs, /请先选择要移动到的知识空间/);
    assert.match(libraryJs, /function renderBulkSpaceOptions\(\)/);
    assert.match(libraryJs, /renderBulkSpaceOptions\(\);/);
});
