// 问答页 Markdown 渲染（marked + DOMPurify）+ 消息复制 / 停止按钮。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "index.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "app.js"), "utf8");

test("index: 本地 vendor 加载 marked/DOMPurify，且 app.js 升级到 v46", () => {
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "vendor", "marked.umd.js")));
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "vendor", "purify.min.js")));
    assert.match(html, /vendor\/marked\.umd\.js\?v=\d+/);
    assert.match(html, /vendor\/purify\.min\.js\?v=\d+/);
    assert.match(html, /<script src="js\/app\.js\?v=46"><\/script>/);
    assert.match(html, /id="stop-btn"/);
});

test("app.js: 回答用 marked 渲染 + DOMPurify 清洗，保留引用装饰", () => {
    assert.match(js, /window\.marked\.parse\(raw, \{ gfm: true, breaks: true \}\)/);
    assert.match(js, /window\.DOMPurify\.sanitize\(html\)/);
    assert.match(js, /function renderMarkdownContent/);
    assert.match(js, /renderMarkdownContent\(contentEl, text\);/);
    assert.match(js, /renderMarkdownContent\(contentEl, m\.content\);/);
    assert.match(js, /createTreeWalker\(contentEl, NodeFilter\.SHOW_TEXT/);
});

test("app.js: 回答有复制按钮，生成中有停止按钮可 abort", () => {
    assert.match(js, /navigator\.clipboard\.writeText\(text\)/);
    assert.match(js, /function addMessageActions/);
    assert.match(js, /addMessageActions\(answerMessage, text\);/);
    assert.match(js, /addMessageActions\(div, m\.content\);/);
    assert.match(js, /activeController\.abort\(\)/);
    assert.match(js, /stopBtn\.style\.display = ""/);
});
