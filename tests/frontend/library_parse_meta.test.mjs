// 知识库文档详情解析元数据静态回归：展示 PDF 页数/OCR/表格与 warnings，脚本 v61。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const html = fs.readFileSync(path.join(FRONTEND, "library.html"), "utf8");
const js = fs.readFileSync(path.join(FRONTEND, "js", "library.js"), "utf8");

test("library: 详情渲染解析元数据与 warnings", () => {
    assert.match(js, /function renderParseMeta\(container, data\)/);
    assert.match(js, /const meta = data\.parse_meta;/);
    assert.match(js, /const warnings = Array\.isArray\(meta\.warnings\) \? meta\.warnings : \[\];/);
    assert.match(js, /infoParts\.push\("页数 " \+ meta\.pages\)/);
    assert.match(js, /if \(meta\.ocr\) infoParts\.push\("已 OCR"\);/);
    assert.match(js, /if \(meta\.tables\) infoParts\.push\("表格 " \+ meta\.tables \+ " 个"\);/);
    assert.match(js, /info\.textContent = "解析信息：" \+ infoParts\.join\(" · "\);/);
    assert.match(js, /warn\.textContent = "解析提示：" \+ warnings\.join\("；"\);/);
    assert.match(js, /renderNote\(detail, data\);\s*renderParseMeta\(detail, data\);\s*renderRaw\(detail, data\);/);
});

test("library: 引入升级后的 library.js?v=67", () => {
    assert.match(html, /<script src="js\/library\.js\?v=67"><\/script>/);
});
