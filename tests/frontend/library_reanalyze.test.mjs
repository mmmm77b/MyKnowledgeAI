// 知识库详情「重新生成笔记」静态回归：按钮调用 /documents/{id}/reanalyze。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const libraryHtml = fs.readFileSync(path.join(FRONTEND, "library.html"), "utf8");
const libraryJs = fs.readFileSync(path.join(FRONTEND, "js", "library.js"), "utf8");

test("library: 详情操作区提供重新生成笔记按钮并 POST /reanalyze", () => {
    assert.match(libraryJs, /reBtn\.textContent = "重新生成笔记";/);
    assert.match(libraryJs, /fetch\(API \+ "\/documents\/" \+ data\.id \+ "\/reanalyze", \{\s*method: "POST",/);
    assert.match(libraryJs, /已提交，笔记与分类判定会在后台重新生成/);
    assert.match(libraryJs, /提交失败：/);
    assert.match(libraryJs, /actions\.appendChild\(reBtn\);/);
});

test("library: 升级到 library.js?v=72", () => {
    assert.match(libraryHtml, /<script src="js\/library\.js\?v=72"><\/script>/);
});
