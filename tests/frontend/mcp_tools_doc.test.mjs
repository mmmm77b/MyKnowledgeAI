// 设置页 MCP Server 说明更新：列出新增的 list_documents / get_document 工具。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const settingsHtml = fs.readFileSync(path.join(ROOT, "frontend", "settings.html"), "utf8");
const settingsJs = fs.readFileSync(path.join(ROOT, "frontend", "js", "settings.js"), "utf8");

test("settings: MCP Server 卡片说明列出 list_documents / get_document 工具与 v48", () => {
    assert.match(settingsJs, /工具 search_kb \/ ask_kb \/ kb_stats \/ list_documents \/ get_document/);
    assert.match(settingsHtml, /<script src="js\/settings\.js\?v=48"><\/script>/);
});
