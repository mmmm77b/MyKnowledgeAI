// Open Notebook 单篇深聊集成：文档详情「就这篇提问」+ source-chat 提示词 + MIT 来源。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "library.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "library.js"), "utf8");
const rag = fs.readFileSync(path.join(ROOT, "backend", "rag_sevice.py"), "utf8");

test("library: 文档详情有「就这篇提问」入口，只选当前文档并打开提问面板", () => {
    assert.match(html, /<script src="js\/library\.js\?v=75"><\/script>/);
    assert.match(js, /💬 就这篇提问/);
    assert.match(js, /function askAboutDocument/);
    assert.match(js, /SELECTED\.clear\(\);\s*SELECTED\.add\(doc\.id\);/);
    assert.match(js, /kbAskPanel\.open = true/);
    assert.match(js, /kbAskInput\.focus\(\)/);
});

test("backend: 单文档范围使用 Open Notebook source-chat 模板并保留 MIT 来源", () => {
    assert.match(rag, /SOURCE_CHAT_TEMPLATE/);
    assert.match(rag, /Adapted from Open Notebook prompts\/source_chat\/system\.jinja/);
    assert.match(rag, /def _is_single_document_scope/);
    assert.match(rag, /\[编号\]/);
    assert.ok(fs.existsSync(path.join(ROOT, "third_party", "open_notebook", "LICENSE")));
    assert.ok(fs.existsSync(path.join(ROOT, "third_party", "open_notebook", "prompts", "source_chat", "system.jinja")));
});
