// 纯文本转义 + 静态页面加载顺序：错误文本不应当变成 HTML。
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

for (const [page, js, oldVersion] of [
    ["library.html", "library.js", "52"],
    ["sources.html", "sources.js", "35"],
    ["hotspots.html", "hotspots.js", "41"],
]) {
    test(`${page}: 先加载转义工具并升级脚本缓存号`, () => {
        const html = fs.readFileSync(path.join(ROOT, "frontend", page), "utf8");
        const helper = html.indexOf('src="js/html-escape.js?v=1"');
        const main = html.indexOf(`src="js/${js}?v=${Number(oldVersion) + 1}"`);
        assert.ok(helper > 0 && main > helper, "helper 应在业务脚本之前");
        const source = fs.readFileSync(path.join(JS, js), "utf8");
        assert.ok(source.includes("escapeHtml("), "业务脚本应使用转义工具");
    });
}
