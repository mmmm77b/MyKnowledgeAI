import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "automations.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "automations.js"), "utf8");

test("automations: 页面提供执行统计容器", () => {
    assert.match(html, /<div class="msg" id="auto-stats"><\/div>/);
    assert.match(html, /<script src="js\/automations\.js\?v=40"><\/script>/);
});

test("automations.js: 展示执行统计/失败率与最近失败摘要", () => {
    assert.match(js, /const statsEl = document.getElementById\("auto-stats"\)/);
    assert.match(js, /api\("\/automations\/runs\/stats"\)/);
    assert.match(js, /执行统计：共 /);
    assert.match(js, /失败率 /);
    assert.match(js, /s\.last_error/);
    assert.match(js, /a\.last_run_status === "error"/);
    assert.match(js, /最近失败：/);
    assert.match(js, /执行统计读取失败/);
    assert.match(js, /await loadStats\(\)/);
});
