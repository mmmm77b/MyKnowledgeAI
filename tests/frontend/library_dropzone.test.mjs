// 知识库拖拽上传：vendor Dropzone 6.3.5，只做 drag/校验，仍走现有 uploadFiles。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "library.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "library.js"), "utf8");

test("library: vendored Dropzone 6.3.5 被引用且带 license", () => {
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "vendor", "dropzone.min.js")));
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "vendor", "dropzone.css")));
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "vendor", "dropzone.LICENSE")));
    assert.match(html, /vendor\/dropzone\.css\?v=\d+/);
    assert.match(html, /vendor\/dropzone\.min\.js\?v=\d+/);
    assert.match(html, /id="upload-dropzone"/);
    assert.match(html, /<script src="js\/library\.js\?v=73"><\/script>/);
});

test("library.js: Dropzone 只接拖拽，addedfiles → uploadFiles（保留汇总）", () => {
    assert.match(js, /window\.Dropzone\.autoDiscover = false/);
    assert.match(js, /new window\.Dropzone\(el,/);
    assert.match(js, /this\.on\("addedfiles"/);
    assert.match(js, /this\.removeAllFiles\(true\)/);
    assert.match(js, /if \(picked\.length\) uploadFiles\(picked\)/);
    assert.match(js, /dictDefaultMessage: "把文件拖到这里/);
});
