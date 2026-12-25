// 知识库批量标签静态回归：工具条输入框/按钮、标签解析、调用 add_tags/remove_tags。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const html = fs.readFileSync(path.join(FRONTEND, "library.html"), "utf8");
const js = fs.readFileSync(path.join(FRONTEND, "js", "library.js"), "utf8");

test("library.html: 批量工具条含标签输入与加/去标签按钮，脚本 v61", () => {
    assert.match(html, /<input id="bulk-tags" type="text" placeholder="标签（逗号分隔）"/);
    assert.match(html, /<button id="bulk-add-tags" type="button">批量加标签<\/button>/);
    assert.match(html, /<button id="bulk-remove-tags" type="button">批量去标签<\/button>/);
    assert.match(html, /<script src="js\/library\.js\?v=69"><\/script>/);
});

test("library.js: 标签解析去空白去重并校验数量", () => {
    assert.match(js, /function parseBulkTagsFromInput\(\)/);
    assert.match(js, /raw\.split\(\/\[,，\]\/\)/);
    assert.match(js, /raw\.split\(\/\[,，\]\/\)\.forEach\(function \(part\) \{/);
    assert.match(js, /const tag = part\.replace\(\/\\s\+\/g, " "\)\.trim\(\);/);
    assert.match(js, /if \(tag && out\.indexOf\(tag\) === -1\) out\.push\(tag\);/);
    assert.match(js, /if \(tags\.length > 20\) \{/);
    assert.match(js, /一次最多 20 个标签/);
    assert.match(js, /请先输入标签（多个用逗号分隔）/);
});

test("library.js: 批量加/去标签调用 POST /documents/bulk 并反馈数量与跳过", () => {
    assert.match(js, /async function bulkApplyTags\(action\)/);
    assert.match(js, /action: action, tags: tags/);
    assert.match(js, /isAdd \? "加标签" : "移除标签"/);
    assert.match(js, /篇因标签超过 20 个被跳过/);
    assert.match(js, /批量加标签失败：/);
    assert.match(js, /批量去标签失败：/);
    assert.match(js, /bulkApplyTags\("add_tags"\);/);
    assert.match(js, /bulkApplyTags\("remove_tags"\);/);
    assert.match(js, /addTagsBtn\.disabled = n === 0;/);
    assert.match(js, /removeTagsBtn\.disabled = n === 0;/);
});
