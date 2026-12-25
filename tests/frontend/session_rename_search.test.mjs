// 会话重命名与搜索静态回归：搜索输入框、前端过滤、重命名按钮调用 PATCH /sessions/{id}。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const indexHtml = fs.readFileSync(path.join(FRONTEND, "index.html"), "utf8");
const appJs = fs.readFileSync(path.join(FRONTEND, "js", "app.js"), "utf8");

test("index: 升级到 app.js?v=46", () => {
    assert.match(indexHtml, /<script src="js\/app\.js\?v=46"><\/script>/);
});

test("app.js: 会话列表前动态插入搜索框并本地过滤标题", () => {
    assert.match(appJs, /let SESSION_QUERY = "";/);
    assert.match(appJs, /let SESSION_CACHE = \[\];/);
    assert.match(appJs, /input\.id = "session-search";/);
    assert.match(appJs, /input\.placeholder = "搜索会话标题…";/);
    assert.match(appJs, /container\.parentNode\.insertBefore\(input, container\);/);
    assert.match(appJs, /SESSION_QUERY = input\.value\.trim\(\)\.toLowerCase\(\);/);
    assert.match(appJs, /renderSessionItems\(SESSION_CACHE\);/);
    assert.match(appJs, /const label = String\(s\.title \|\| \("对话 " \+ s\.id\)\)\.toLowerCase\(\);/);
    assert.match(appJs, /list\.length \? "没有匹配的会话" : "暂无历史对话"/);
});

test("app.js: 会话项有重命名按钮并调用 PATCH /sessions/{id}", () => {
    assert.match(appJs, /rename\.className = "session-delete session-rename";/);
    assert.match(appJs, /rename\.title = "重命名会话";/);
    assert.match(appJs, /renameSession\(s\.id, s\.title \|\| `对话 \$\{s\.id\}`\);/);
    assert.match(appJs, /async function renameSession\(sessionId, currentTitle\)/);
    assert.match(appJs, /const input = prompt\("重命名会话（最多 60 字）", currentTitle \|\| ""\);/);
    assert.match(appJs, /const title = input\.replace\(\/\\s\+\/g, " "\)\.trim\(\);/);
    assert.match(appJs, /fetch\(API_BASE \+ "\/sessions\/" \+ sessionId, \{\s*method: "PATCH",/);
    assert.match(appJs, /alert\("重命名失败：" \+ e\.message\);/);
});
