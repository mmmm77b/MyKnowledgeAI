// 纯文本转义 + 外链协议过滤 + 静态页面加载顺序：错误文本不应当变成 HTML。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const JS = path.join(ROOT, "frontend", "js");
const require = createRequire(import.meta.url);

test("html-escape: HTML 元字符转义且保留文本", () => {
    const { escapeHtml } = require(path.join(JS, "html-escape.js"));
    assert.equal(escapeHtml("<img src=x onerror=alert(1)>"), "&lt;img src=x onerror=alert(1)&gt;");
    assert.equal(escapeHtml(`<b class="x" data-a='y'>A&B</b>`), "&lt;b class=&quot;x&quot; data-a=&#39;y&#39;&gt;A&amp;B&lt;/b&gt;");
    assert.equal(escapeHtml(null), "");
    assert.equal(escapeHtml(undefined), "");
    assert.equal(escapeHtml(0), "0");
});

test("html-escape: safeHttpUrl 只放行 http/https", () => {
    const { safeHttpUrl } = require(path.join(JS, "html-escape.js"));
    assert.equal(safeHttpUrl("https://example.com/a?b=1"), "https://example.com/a?b=1");
    assert.equal(safeHttpUrl(" http://example.com/x "), "http://example.com/x");
    assert.equal(safeHttpUrl("javascript:alert(1)"), "");
    assert.equal(safeHttpUrl("data:text/html,<script>alert(1)</script>"), "");
    assert.equal(safeHttpUrl("vbscript:msgbox(1)"), "");
    assert.equal(safeHttpUrl("file:///C:/secret.txt"), "");
    assert.equal(safeHttpUrl("/relative/path"), "");
    assert.equal(safeHttpUrl(""), "");
    assert.equal(safeHttpUrl(null), "");
    assert.equal(safeHttpUrl(undefined), "");
});

for (const [page, js, oldVersion] of [
    ["library.html", "library.js", "53"],
    ["sources.html", "sources.js", "36"],
    ["hotspots.html", "hotspots.js", "42"],
]) {
    test(`${page}: 先加载转义工具并升级脚本缓存号`, () => {
        const html = fs.readFileSync(path.join(ROOT, "frontend", page), "utf8");
        const helper = html.indexOf('src="js/html-escape.js?v=2"');
        const main = html.indexOf(`src="js/${js}?v=${Number(oldVersion) + 1}"`);
        assert.ok(helper > 0 && main > helper, "helper 应在业务脚本之前");
        const source = fs.readFileSync(path.join(JS, js), "utf8");
        assert.ok(source.includes("MKAI_HTML.escapeHtml("), "业务脚本应使用 MKAI_HTML.escapeHtml");
    });
}

for (const js of ["library.js", "hotspots.js", "sources.js"]) {
    test(`${js}: 不留裸 escapeHtml( 调用，且外链先过 safeHttpUrl`, () => {
        const source = fs.readFileSync(path.join(JS, js), "utf8");
        const withoutPrefixed = source.replace(/MKAI_HTML\.escapeHtml\(/g, "");
        assert.ok(!/\bescapeHtml\(/.test(withoutPrefixed), "应统一走 MKAI_HTML.escapeHtml");
        if (js !== "sources.js") {
            assert.ok(source.includes("MKAI_HTML.safeHttpUrl("), "外链 href 应先经 safeHttpUrl 过滤");
        }
    });
}
