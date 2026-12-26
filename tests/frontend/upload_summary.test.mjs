// 多文件批量上传：纯逻辑汇总文案（node:vm）+ library 页面静态断言。
import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const SRC = fs.readFileSync(path.join(FRONTEND, "js", "upload-summary.js"), "utf8");
const libraryHtml = fs.readFileSync(path.join(FRONTEND, "library.html"), "utf8");
const libraryJs = fs.readFileSync(path.join(FRONTEND, "js", "library.js"), "utf8");

function loadUploadApi() {
    const ctx = { window: {}, console };
    vm.createContext(ctx);
    vm.runInContext(SRC, ctx);
    return ctx.window.MKAI_UPLOAD;
}

test("upload-summary: 单文件成功/重复/失败沿用原有文案", () => {
    const api = loadUploadApi();
    assert.equal(
        api.formatUploadSummary({ total: 1, success: [{ name: "a.md" }] }),
        "已上传：a.md");
    assert.equal(
        api.formatUploadSummary({ total: 1, duplicate: [{ name: "a.md", title: "重复标题" }] }),
        "重复内容，已跳过（重复标题）");
    assert.equal(
        api.formatUploadSummary({ total: 1, failed: [{ name: "b.pdf", error: "解析失败" }] }),
        "上传失败：解析失败");
});

test("upload-summary: 批量结果汇总成功/重复/失败数量与明细", () => {
    const api = loadUploadApi();
    const text = api.formatUploadSummary({
        total: 4,
        success: [{ name: "a.md" }, { name: "b.txt" }],
        duplicate: [{ name: "c.pdf", title: "C" }],
        failed: [{ name: "d.exe", error: "不支持的文件类型" }],
    });
    assert.match(text, /^批量上传完成：共 4 篇 · 成功 2 篇 · 重复跳过 1 篇 · 失败 1 篇/);
    assert.match(text, /；成功：a\.md、b\.txt/);
    assert.match(text, /；重复：c\.pdf/);
    assert.match(text, /；失败：d\.exe：不支持的文件类型/);
    // 未传 total 时按三类数量求和
    const inferred = api.formatUploadSummary({
        success: [{ name: "ok.md" }], duplicate: [{ name: "x" }], failed: [],
    });
    assert.match(inferred, /^批量上传完成：共 2 篇/);
});

test("library.html: 上传 input 支持 multiple 并先加载 upload-summary.js", () => {
    assert.match(libraryHtml, /<input type="file" id="upload-file" multiple accept="\.txt,\.md,\.pdf,\.docx,\.srt,\.vtt,\.html,\.htm"/);
    assert.match(libraryHtml, /上传文档（可多选/);
    const helper = libraryHtml.indexOf('src="js/upload-summary.js?v=1"');
    const main = libraryHtml.indexOf('src="js/library.js?v=75"');
    assert.ok(helper > 0 && main > helper, "upload-summary.js 应在 library.js 之前");
});

test("library.js: 逐文件上传并在上传中禁用输入框防重复提交", () => {
    assert.match(libraryJs, /let uploadBusy = false;/);
    assert.match(libraryJs, /if \(uploadBusy\) return;/);
    assert.match(libraryJs, /uploadInput\.disabled = true;/);
    assert.match(libraryJs, /uploadInput\.disabled = false;/);
    assert.match(libraryJs, /for \(let i = 0; i < files\.length; i\+\+\)/);
    assert.match(libraryJs, /postUploadFile\(file\)/);
    assert.match(libraryJs, /summary\.success\.push/);
    assert.match(libraryJs, /summary\.duplicate\.push/);
    assert.match(libraryJs, /summary\.failed\.push/);
    assert.match(libraryJs, /formatUploadSummary\(summary\)/);
    assert.match(libraryJs, /const files = event\.target\.files \? Array\.from\(event\.target\.files\) : \[\];/);
});
