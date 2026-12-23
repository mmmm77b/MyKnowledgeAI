import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "settings.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "settings.js"), "utf8");
const loginHtml = fs.readFileSync(path.join(ROOT, "frontend", "login.html"), "utf8");

test("settings.js: 修改密码卡片含确认密码与前端校验", () => {
    assert.match(js, /card\("修改密码", "需要先开启鉴权（MKAI_AUTH=1）并登录；新密码至少 8 位，改完需重新登录"\)/);
    assert.match(js, /newP\.placeholder = "新密码（至少 8 位）"/);
    assert.match(js, /newP2\.placeholder = "确认新密码"/);
    assert.match(js, /if \(!oldP\.value\) \{ setPwdMsg\("请输入旧密码", true\); return; \}/);
    assert.match(js, /if \(newP\.value\.length < 8\) \{ setPwdMsg\("新密码至少 8 位", true\); return; \}/);
    assert.match(js, /if \(newP\.value !== newP2\.value\) \{ setPwdMsg\("两次输入的新密码不一致", true\); return; \}/);
    assert.doesNotMatch(js, /新密码（至少 4 位）/);
    assert.doesNotMatch(js, /🔒 改密码/);
});

test("settings.js: 改密成功后提示重新登录并跳转 login.html", () => {
    assert.match(js, /pBtn\.textContent = "修改密码"/);
    assert.match(js, /fetch\(API \+ "\/auth\/password", \{/);
    assert.match(js, /setPwdMsg\("密码已修改，请重新登录…", false\)/);
    assert.match(js, /setTimeout\(function \(\) \{ window\.location\.href = "login\.html"; \}, 800\)/);
    assert.match(js, /setPwdMsg\("修改密码失败：" \+ e\.message, true\)/);
    assert.match(html, /<script src="js\/settings\.js\?v=52"><\/script>/);
    assert.match(loginHtml, /忘记密码？请联系管理员在「用户管理」中重置密码。/);
});
