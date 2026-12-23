// 知识库导入 JSON 静态回归：入口控件 + 解析/请求/结果提示 + 防重。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const html = fs.readFileSync(path.join(FRONTEND, "library.html"), "utf8");
const js = fs.readFileSync(path.join(FRONTEND, "js", "library.js"), "utf8");

test("library.html: 提供导入 JSON 入口并升级脚本 v61", () => {
    assert.match(html, /<input type="file" id="import-json" accept="\.json,application\/json"[^>]*>/);
    assert.match(html, /导入 JSON/);
    assert.match(html, /<script src="js\/library\.js\?v=61"><\/script>/);
});

test("library.js: 读取文件 JSON 并 POST /documents/import，展示导入结果与失败", () => {
    assert.match(js, /const importInput = document\.getElementById\("import-json"\);/);
    assert.match(js, /let importBusy = false;/);
    assert.match(js, /async function importJsonFile\(file\)/);
    assert.match(js, /JSON\.parse\(await file\.text\(\)\)/);
    assert.match(js, /不是有效的 JSON 文件/);
    assert.match(js, /fetch\(API \+ "\/documents\/import", \{\s*method: "POST"/);
    assert.match(js, /导入完成：新增 /);
    assert.match(js, /跳过重复 /);
    assert.match(js, /导入失败：/);
    assert.match(js, /importInput\.disabled = true;/);
    assert.match(js, /importInput\.disabled = false;/);
    assert.match(js, /importJsonFile\(file\);/);
});
