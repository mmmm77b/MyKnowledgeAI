// 页面级静态回归：HTML 头、本地资源存在性、缓存号、CSS 版本一致、导航覆盖、ID 唯一。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");

function htmlFiles() {
    return fs.readdirSync(FRONTEND).filter(function (name) { return name.endsWith(".html"); }).sort();
}

function readPage(name) {
    return fs.readFileSync(path.join(FRONTEND, name), "utf8");
}

function attrValues(html, attr) {
    const out = [];
    const re = new RegExp(`<[^>]+\\s${attr}="([^"]+)"`, "g");
    let m;
    while ((m = re.exec(html)) !== null) out.push(m[1]);
    return out;
}

function isLocalAsset(value) {
    if (!value) return false;
    if (/^(https?:|mailto:|data:|#|javascript:)/i.test(value)) return false;
    return /\.(js|css)(\?|#|$)/i.test(value);
}

test("pages: 恰好 10 个页面且都带 UTF-8 / viewport / 标题", () => {
    const files = htmlFiles();
    assert.equal(files.length, 10, `页面数量异常: ${files.join(", ")}`);
    for (const page of files) {
        const html = readPage(page);
        assert.match(html, /<meta\s+charset="UTF-8">/i, `${page} 缺少 UTF-8 meta`);
        assert.match(html, /<meta\s+name="viewport"/i, `${page} 缺少 viewport meta`);
        const m = /<title>([^<]*)<\/title>/i.exec(html);
        assert.ok(m && m[1].trim().length > 0, `${page} 标题为空`);
    }
});

test("pages: 本地 JS/CSS 资源存在且都带 ?v= 缓存号", () => {
    for (const page of htmlFiles()) {
        const html = readPage(page);
        for (const attr of ["src", "href"]) {
            for (const value of attrValues(html, attr)) {
                if (!isLocalAsset(value)) continue;
                const clean = value.split(/[?#]/)[0];
                const file = path.join(FRONTEND, clean);
                assert.ok(fs.existsSync(file), `${page} 引用了不存在的资源: ${value}`);
                assert.match(value, /\?v=\d+$/, `${page} 的资源缺少 ?v= 缓存号: ${value}`);
            }
        }
    }
});

test("pages: 所有页面的同名 CSS 缓存号一致（避免部分页面缓存旧样式）", () => {
    const versions = new Map(); // css 文件名 -> Map(version -> [pages])
    for (const page of htmlFiles()) {
        const html = readPage(page);
        const re = /href="css\/([a-z0-9-]+\.css)\?v=(\d+)"/gi;
        let m;
        while ((m = re.exec(html)) !== null) {
            if (!versions.has(m[1])) versions.set(m[1], new Map());
            const byVer = versions.get(m[1]);
            if (!byVer.has(m[2])) byVer.set(m[2], []);
            byVer.get(m[2]).push(page);
        }
    }
    assert.ok(versions.has("style.css"), "没有任何页面引用 style.css");
    assert.ok(versions.has("minimal-theme.css"), "没有任何页面引用 minimal-theme.css");
    for (const [css, byVer] of versions) {
        assert.equal(byVer.size, 1,
            `${css} 缓存号不一致: ` + JSON.stringify(Object.fromEntries(byVer)));
    }
    // 每个内容页（含 login）都要有这两个公共样式
    for (const page of htmlFiles()) {
        const html = readPage(page);
        assert.match(html, /href="css\/style\.css\?v=\d+"/, `${page} 缺少 style.css`);
        assert.match(html, /href="css\/minimal-theme\.css\?v=\d+"/, `${page} 缺少 minimal-theme.css`);
    }
});

test("pages: 侧栏导航覆盖全部 9 个业务页且各页占位一致", () => {
    const shell = fs.readFileSync(path.join(FRONTEND, "js", "shell.js"), "utf8");
    const hrefs = [];
    const re = /href:\s*"([a-z0-9-]+\.html)"/g;
    let m;
    while ((m = re.exec(shell)) !== null) hrefs.push(m[1]);
    assert.equal(new Set(hrefs).size, 9, `导航项数量异常: ${hrefs.join(", ")}`);
    for (const href of hrefs) {
        assert.ok(fs.existsSync(path.join(FRONTEND, href)), `导航指向不存在的页面: ${href}`);
    }
    const pagesWithSidebar = htmlFiles().filter(function (page) {
        return /id="app-sidebar"/.test(readPage(page));
    });
    const expected = htmlFiles().filter(function (page) { return page !== "login.html"; });
    assert.deepEqual(pagesWithSidebar, expected, "除 login.html 外都应放 #app-sidebar 占位");
    assert.deepEqual([...hrefs].sort(), expected.sort(), "导航项应覆盖除 login.html 外的全部页面");
});

test("pages: library.html 知识空间工具条包含排序/归档控件", () => {
    const html = readPage("library.html");
    for (const id of ["space-filter", "space-up", "space-down", "space-archive",
                      "space-show-archived", "space-rename", "space-delete"]) {
        assert.ok(html.includes(`id="${id}"`), `缺少知识空间控件 #${id}`);
    }
});

test("pages: 单页内元素 id 不重复", () => {
    for (const page of htmlFiles()) {
        const html = readPage(page);
        const ids = attrValues(html, "id");
        const seen = new Set();
        const dup = [];
        for (const id of ids) {
            if (seen.has(id)) dup.push(id);
            seen.add(id);
        }
        assert.deepEqual(dup, [], `${page} 存在重复 id: ${dup.join(", ")}`);
    }
});
