// 知识库页「文档更新监视 + GitHub 项目更新订阅」静态回归。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "library.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "library.js"), "utf8");

test("library.html: 含 GitHub 项目更新订阅条并升级 library.js?v=73", () => {
    assert.match(html, /id="gh-watch-bar"/);
    assert.match(html, /id="gh-repo-input"/);
    assert.match(html, /id="gh-watch-add"/);
    assert.match(html, /id="gh-watch-list"/);
    assert.match(html, /<script src="js\/library\.js\?v=73"><\/script>/);
});

test("library.js: 文档详情有更新监视入口（GET/POST/DELETE watch）", () => {
    assert.match(js, /renderWatch\(detail, data\);/);
    assert.match(js, /\/documents\/" \+ data\.id \+ "\/watch"/);
    assert.match(js, /\/watches\/" \+ watch\.id/);
});

test("library.js: GitHub 项目更新订阅调用 /watches/github 与列表/同步/取消", () => {
    assert.match(js, /\/watches\?source_type=github_repo/);
    assert.match(js, /\/watches\/github/);
    assert.match(js, /\/watches\/" \+ w\.id \+ "\/run"/);
    assert.match(js, /loadGhWatches\(\);/);
});
