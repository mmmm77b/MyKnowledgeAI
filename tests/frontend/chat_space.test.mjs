// 问答页知识空间筛选静态回归：下拉、space_id 透传、localStorage 记忆与失效回退。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const indexHtml = fs.readFileSync(path.join(FRONTEND, "index.html"), "utf8");
const appJs = fs.readFileSync(path.join(FRONTEND, "js", "app.js"), "utf8");

test("index: 问答页包含知识空间下拉并升级 app.js?v=42", () => {
    assert.match(indexHtml, /<select id="chat-space" aria-label="问答检索知识空间">/);
    assert.match(indexHtml, /<label for="chat-space">知识空间<\/label>/);
    assert.match(indexHtml, /<option value="">全部知识<\/option>/);
    assert.match(indexHtml, /<script src="js\/app\.js\?v=42"><\/script>/);
});

test("app.js: 空间下拉从 /spaces 加载并用 localStorage 记忆选择", () => {
    assert.match(appJs, /const CHAT_SPACE_KEY = "mkai_chat_space";/);
    assert.match(appJs, /const data = await apiGet\("\/spaces"\);/);
    assert.match(appJs, /allOpt\.textContent = "全部知识";/);
    assert.match(appJs, /ungroupedOpt\.textContent = "未分组 \(" \+ ungrouped \+ "\)";/);
    assert.match(appJs, /item\.name \+ " \(" \+ \(item\.document_count \|\| 0\) \+ "\)"/);
    assert.match(appJs, /setStoredChatSpace\(chatSpace\.value\)/);
    assert.match(appJs, /if \(chatSpaceId !== null\) chatBody\.space_id = chatSpaceId;/);
    assert.match(appJs, /loadChatSpaces\(\);/);
});

test("app.js: 记住的空间已删除时回退全部并清掉记忆", () => {
    assert.match(appJs, /const exists = !!prev && \[\.\.\.chatSpace\.options\]\.some/);
    assert.match(appJs, /chatSpace\.value = exists \? prev : "";/);
    assert.match(appJs, /if \(prev && !exists\) \{[\s\S]*?setStoredChatSpace\(""\);/);
});

test("app.js: 未选择空间时不传 space_id（保持全库兼容）", () => {
    assert.match(appJs, /if \(!chatSpace \|\| chatSpace\.value === ""\) return null;/);
    assert.doesNotMatch(appJs, /space_id:\s*0\b/);
});
