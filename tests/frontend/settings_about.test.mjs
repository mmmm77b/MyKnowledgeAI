// 设置页「关于」tab 系统信息静态回归：读取 /system/info 展示版本/schema/迁移/运行环境并可刷新。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const settingsHtml = fs.readFileSync(path.join(ROOT, "frontend", "settings.html"), "utf8");
const settingsJs = fs.readFileSync(path.join(ROOT, "frontend", "js", "settings.js"), "utf8");

test("settings: 关于 tab 新增系统信息卡片并请求 /system/info", () => {
    assert.match(settingsJs, /const infoCard = card\("系统信息", "来自 GET \/system\/info/);
    assert.match(settingsJs, /async function loadSystemInfo\(\)/);
    assert.match(settingsJs, /fetch\(API \+ "\/system\/info"\)/);
    assert.match(settingsJs, /ab\.appendChild\(infoCard\);\s*loadSystemInfo\(\);/);
});

test("settings: 系统信息展示版本/schema/待跑迁移/python/platform/uptime/数据目录并支持刷新", () => {
    assert.match(settingsJs, /infoBody\.appendChild\(row\("应用版本", "v" \+ \(info\.app_version \|\| "-"\)\)\)/);
    assert.match(settingsJs, /infoBody\.appendChild\(row\("Schema", "v" \+ schemaVersion \+ "（最新 v" \+ schemaLatest \+ "）"\)\)/);
    assert.match(settingsJs, /infoBody\.appendChild\(row\("待跑迁移", pending\.length \? pending\.join\("、"\) : "无"\)\)/);
    assert.match(settingsJs, /infoBody\.appendChild\(row\("Python", info\.python \|\| "-"\)\)/);
    assert.match(settingsJs, /infoBody\.appendChild\(row\("平台", info\.platform \|\| "-"\)\)/);
    assert.match(settingsJs, /infoBody\.appendChild\(row\("运行时长", formatUptime\(info\.uptime_seconds\)\)\)/);
    assert.match(settingsJs, /infoBody\.appendChild\(row\("数据目录", info\.data_dir \|\| "-"\)\)/);
    assert.match(settingsJs, /infoBtn\.textContent = "刷新系统信息";/);
    assert.match(settingsJs, /infoBtn\.addEventListener\("click", loadSystemInfo\);/);
    assert.match(settingsJs, /系统信息读取失败：/);
    assert.match(settingsHtml, /<script src="js\/settings\.js\?v=52"><\/script>/);
});
