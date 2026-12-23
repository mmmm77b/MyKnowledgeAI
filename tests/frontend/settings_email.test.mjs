// 设置页邮件推送卡片静态回归：脱敏展示 + 测试发送入口 + 不回显密码。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const settingsHtml = fs.readFileSync(path.join(FRONTEND, "settings.html"), "utf8");
const settingsJs = fs.readFileSync(path.join(FRONTEND, "js", "settings.js"), "utf8");

test("settings: 邮件推送卡片读取脱敏状态并提示环境变量", () => {
    assert.match(settingsJs, /const email = system\.email \|\| \{\}/);
    assert.match(settingsJs, /email\.enabled \? "已启用" : "未配置（仅站内通知）"/);
    assert.match(settingsJs, /MKAI_SMTP_HOST/);
    assert.match(settingsJs, /MKAI_SMTP_PASSWORD/);
    assert.match(settingsJs, /email\.has_password \? "已配置（不回显）" : "未设置"/);
    assert.match(settingsJs, /MKAI_SMTP_VERIFY_TLS/);
    assert.match(settingsJs, /email\.verify_tls === false \? "已关闭（不校验证书，仅自建\/内网）" : "校验服务器证书"/);
});

test("settings: 邮件卡片提供发送测试邮件按钮调用 /settings/email/test", () => {
    assert.match(settingsJs, /emailBtn\.textContent = "发送测试邮件"/);
    assert.match(settingsJs, /fetch\(API \+ "\/settings\/email\/test", \{ method: "POST" \}\)/);
    assert.match(settingsJs, /测试邮件已发送（收件人：/);
    assert.match(settingsJs, /发送失败：/);
});

test("settings: 邮件状态绝不读取或展示密码原文", () => {
    assert.doesNotMatch(settingsJs, /email\.password\b/);
    assert.doesNotMatch(settingsJs, /\bpassword\s*:\s*email/);
    assert.doesNotMatch(settingsJs, /\.password\b/);
});

test("settings: 邮件卡片展示最近发信状态与脱敏错误", () => {
    assert.match(settingsJs, /const lastSend = email\.last_send \|\| \{\};/);
    assert.match(settingsJs, /emailCard\.appendChild\(row\("最近发信", sourceLabel \+ " · " \+ lastSend\.last_attempt_at\)\);/);
    assert.match(settingsJs, /emailCard\.appendChild\(row\("上次成功", lastSend\.last_success_at \|\| "暂无"\)\);/);
    assert.match(settingsJs, /if \(lastSend\.last_error\) \{/);
    assert.match(settingsJs, /emailCard\.appendChild\(row\("最近错误", lastSend\.last_error\)\);/);
    assert.match(settingsJs, /if \(lastSend\.last_error_hint\) \{/);
    assert.match(settingsJs, /emailCard\.appendChild\(row\("错误诊断",/);
    assert.match(settingsJs, /lastSend\.last_error_code \? "\[" \+ lastSend\.last_error_code \+ "\] " : ""/);
    assert.match(settingsJs, /lastSend\.last_source === "test" \? "测试发送"/);
    assert.match(settingsJs, /lastSend\.last_source === "notify" \? "通知推送" : "发送"/);
});

test("settings: 引入升级后的 settings.js?v=51", () => {
    assert.match(settingsHtml, /<script src="js\/settings\.js\?v=51"><\/script>/);
});
