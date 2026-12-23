// 单会话导出静态回归：会话项导出按钮与 GET /sessions/{id}/export 入口。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const indexHtml = fs.readFileSync(path.join(FRONTEND, "index.html"), "utf8");
const appJs = fs.readFileSync(path.join(FRONTEND, "js", "app.js"), "utf8");

test("index: 升级到 app.js?v=44（含会话导出入口）", () => {
    assert.match(indexHtml, /<script src="js\/app\.js\?v=44"><\/script>/);
});

test("app.js: 会话项提供导出按钮并打开 /sessions/{id}/export?format=markdown", () => {
    assert.match(appJs, /function exportSession\(sessionId\)/);
    assert.match(appJs, /API_BASE \+ "\/sessions\/" \+ sessionId \+ "\/export\?format=markdown"/);
    assert.match(appJs, /exp\.className = "session-delete session-export";/);
    assert.match(appJs, /exp\.title = "导出会话（Markdown）";/);
    assert.match(appJs, /exportSession\(s\.id\);/);
    assert.match(appJs, /item\.appendChild\(title\);\s*item\.appendChild\(exp\);\s*item\.appendChild\(rename\);\s*item\.appendChild\(del\);/);
});
