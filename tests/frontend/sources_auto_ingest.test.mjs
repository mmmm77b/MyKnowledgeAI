// 采集源「直连知识库」：卡片 checkbox + 目标空间 → payload.kb_space_id，sources.js v39。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "sources.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "sources.js"), "utf8");

test("sources: 源卡片有「直连知识库」checkbox + 目标空间并升级 sources.js?v=39", () => {
    assert.match(html, /<script src="js\/sources\.js\?v=39"><\/script>/);
    assert.match(js, /class="kb-direct"/);
    assert.match(js, /class="kb-space"/);
    assert.match(js, /kbDirectEl\.checked = hasDirect/);
    assert.match(js, /kb_space_id: \(kbDirectEl && kbDirectEl\.checked\)/);
    assert.match(js, /async function loadSourceSpaces/);
});
