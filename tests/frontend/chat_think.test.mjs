// 问答页「思考模式」开关静态回归：在输入框上方、持久化、发请求带 think。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const indexHtml = fs.readFileSync(path.join(ROOT, "frontend", "index.html"), "utf8");
const appJs = fs.readFileSync(path.join(ROOT, "frontend", "js", "app.js"), "utf8");
const themeCss = fs.readFileSync(path.join(ROOT, "frontend", "css", "minimal-theme.css"), "utf8");

test("index: 思考模式开关在输入框上方", () => {
    assert.match(indexHtml, /<div class="chat-scope chat-think-row">/);
    assert.match(indexHtml, /<label for="chat-think">思考模式<\/label>/);
    assert.match(indexHtml, /<input type="checkbox" id="chat-think" aria-label="模型思考模式">/);
    assert.ok(indexHtml.indexOf('id="chat-think"') > 0);
    assert.ok(indexHtml.indexOf('id="chat-think"') < indexHtml.indexOf('id="question-input"'));
    assert.match(indexHtml, /<script src="js\/app\.js\?v=45"><\/script>/);
});

test("app.js: 思考模式用 localStorage 记住并随 chat 请求发送 think", () => {
    assert.match(appJs, /const CHAT_THINK_KEY = "mkai_chat_think";/);
    assert.match(appJs, /chatThink\.checked = getStoredChatThink\(\);/);
    assert.match(appJs, /setStoredChatThink\(chatThink\.checked\);/);
    assert.match(appJs, /think: !!\(chatThink && chatThink\.checked\),/);
});

test("theme: 思考模式开关有轨道样式", () => {
    assert.match(themeCss, /\.think-toggle \.think-track/);
    assert.match(themeCss, /\.think-toggle input:checked \+ \.think-track/);
});
