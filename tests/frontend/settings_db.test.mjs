// 设置页数据库维护静态回归：展示缺失向量并支持一键补算。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const settingsJs = fs.readFileSync(path.join(ROOT, "frontend", "js", "settings.js"), "utf8");

test("settings: 数据库状态展示 missing_vectors 与 embedding 不一致提示", () => {
    assert.match(settingsJs, /" · 缺失向量 " \+ \(s\.missing_vectors != null \? s\.missing_vectors : 0\)/);
    assert.match(settingsJs, /s\.embedding && s\.embedding\.match === false && s\.embedding\.message/);
});

test("settings: 数据库维护提供补算缺失向量按钮调用 /db/reindex-vectors", () => {
    assert.match(settingsJs, /dbBtn\("补算缺失向量"/);
    assert.match(settingsJs, /fetch\(API \+ "\/db\/reindex-vectors", \{ method: "POST" \}\)/);
    assert.match(settingsJs, /补算完成：成功 /);
    assert.match(settingsJs, /仍缺 /);
    assert.match(settingsJs, /补算失败：/);
    // 补算完成后刷新数据库状态
    assert.match(settingsJs, /dbMsg\.textContent = "补算完成：[\s\S]*?loadDbStatus\(\);/);
});
