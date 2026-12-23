// 设置页自动备份状态静态回归：数据库维护卡片展示 /db/status.auto_backup。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const settingsHtml = fs.readFileSync(path.join(ROOT, "frontend", "settings.html"), "utf8");
const settingsJs = fs.readFileSync(path.join(ROOT, "frontend", "js", "settings.js"), "utf8");

test("settings: 数据库维护卡片读取 auto_backup 并展示启用/间隔", () => {
    assert.match(settingsJs, /const ab = s\.auto_backup \|\| \{\}/);
    assert.match(settingsJs, /自动备份：/);
    assert.match(settingsJs, /ab\.enabled \? "已启用（每 " \+ ab\.interval_hours \+ " 小时）"/);
    assert.match(settingsJs, /未启用（设置 MKAI_AUTO_BACKUP_HOURS 开启）/);
    assert.match(settingsJs, /const dbAuto = document\.createElement\("div"\)/);
    assert.match(settingsJs, /dbCard\.appendChild\(dbInfo\);\s*dbCard\.appendChild\(dbAuto\);/);
});

test("settings: 自动备份状态展示上次成功/最近备份/最近错误", () => {
    assert.match(settingsJs, /上次成功 " \+ \(ab\.last_success_at \|\| "暂无"\)/);
    assert.match(settingsJs, /if \(ab\.last_backup\) autoText \+= " · 最近备份 " \+ ab\.last_backup/);
    assert.match(settingsJs, /if \(ab\.last_error\) autoText \+= " · 最近错误 " \+ ab\.last_error/);
    assert.match(settingsHtml, /<script src="js\/settings\.js\?v=46"><\/script>/);
});
