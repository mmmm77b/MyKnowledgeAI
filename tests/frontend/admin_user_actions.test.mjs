import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "admin.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "admin.js"), "utf8");

test("admin.html: 说明含重置密码/强制下线并升级 admin.js?v=37", () => {
    assert.match(html, /重置密码、强制下线/);
    assert.match(html, /src="js\/admin\.js\?v=37"/);
});

test("admin.js: 用户行提供重置密码与强制下线操作", () => {
    assert.match(js, /resetBtn\.textContent = "重置密码"/);
    assert.match(js, /\/auth\/users\/" \+ u\.id \+ "\/reset-password"/);
    assert.match(js, /body: JSON\.stringify\(\{ new_password: pwd \}\)/);
    assert.match(js, /已重置 " \+ u\.username \+ " 的密码，其所有会话已下线/);
    assert.match(js, /重置失败：" \+ e\.message/);
    assert.match(js, /logoutBtn\.textContent = "强制下线"/);
    assert.match(js, /\/auth\/users\/" \+ u\.id \+ "\/force-logout"/);
    assert.match(js, /confirm\("强制下线用户 " \+ u\.username/);
    assert.match(js, /已强制下线 " \+ u\.username/);
    assert.match(js, /强制下线失败：" \+ e\.message/);
});
