// 采集源「自动收录」开关：卡片 checkbox → payload.auto_ingest，sources.js v38。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "sources.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "sources.js"), "utf8");

test("sources: 源卡片有「自动收录」checkbox 并升级 sources.js?v=38", () => {
    assert.match(html, /<script src="js\/sources\.js\?v=38"><\/script>/);
    assert.match(js, /class="auto-ingest"/);
    assert.match(js, /autoIngestEl\.checked = Boolean\(source\.auto_ingest\)/);
    assert.match(js, /auto_ingest: Boolean\(autoIngestEl && autoIngestEl\.checked\)/);
});
