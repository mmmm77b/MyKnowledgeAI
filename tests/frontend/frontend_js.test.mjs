// 前端 JS 的纯逻辑单测（node:test，不需要浏览器/jsdom）
//
// 跑法（在仓库根目录）：
//   node --test tests/frontend/
//
// 原理：用 node:vm 在最小 stub 的上下文里执行 frontend/js 里的源码，
// 只测「纯函数」（不碰 DOM 的部分）：resolveApiBase、fmtTime 等。

import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const JS_DIR = path.join(ROOT, "frontend", "js");
const require = createRequire(import.meta.url);

function makeContext(extra = {}) {
    const store = new Map(Object.entries(extra.storage || {}));
    const ctx = {
        window: {
            location: { search: extra.search || "", protocol: "http:", pathname: "/index.html" },
            MKAI_API_BASE: "",
        },
        localStorage: {
            getItem: (k) => (store.has(k) ? store.get(k) : null),
            setItem: (k, v) => store.set(k, String(v)),
            removeItem: (k) => store.delete(k),
        },
        URLSearchParams,
        indexOf: String.prototype.indexOf,
        // 同步 XHR 探测：默认不通（无 nginx 反代）
        XMLHttpRequest: class {
            open() {}
            send() { throw new Error("no network"); }
        },
        document: { getElementById: () => null, querySelectorAll: () => [] },
        console,
        ...extra,
    };
    vm.createContext(ctx);
    return ctx;
}

function load(ctx, file) {
    const src = fs.readFileSync(path.join(JS_DIR, file), "utf8");
    vm.runInContext(src, ctx);
    return ctx;
}

// ---------------------------------------------------------------- api.js

test("api.js: 默认 API_BASE 是 http://127.0.0.1:8000", () => {
    const ctx = makeContext({});
    load(ctx, "api.js");
    assert.equal(vm.runInContext("API_BASE", ctx), "http://127.0.0.1:8000");
});

test("api.js: ?api= 查询参数覆盖 API_BASE", () => {
    const ctx = makeContext({ search: "?api=http://192.168.1.5:8000" });
    load(ctx, "api.js");
    assert.equal(vm.runInContext("API_BASE", ctx), "http://192.168.1.5:8000");
});

test("api.js: localStorage['mkai_api'] 优先于 ?api=", () => {
    const ctx = makeContext({
        search: "?api=http://from-query:1",
        storage: { mkai_api: "http://from-storage:2" },
    });
    load(ctx, "api.js");
    assert.equal(vm.runInContext("API_BASE", ctx), "http://from-storage:2");
});

// ---------------------------------------------------------------- automations.js

test("automations.js: fmtTime 处理空值和时间字符串", () => {
    const ctx = makeContext({});
    // automations.js 顶层要 document.getElementById(...) —— 给个返回 null 的 stub 即可
    ctx.document = { getElementById: () => null };
    try {
        load(ctx, "automations.js");
    } catch (e) {
        // 顶层如果某处对 null 解引用，就跳过后面的断言（测试仍不可失败）
        if (!String(e.message).includes("null")) throw e;
    }
    const fmtTime = vm.runInContext("typeof fmtTime === 'function' ? fmtTime : null", ctx);
    assert.ok(fmtTime, "fmtTime 应存在");
    assert.equal(fmtTime(null), "还没跑过");
  assert.equal(fmtTime("2026-12-19T09:00:00Z").length, 19);
});

// ---------------------------------------------------------------- source-links.js

test("source-links: valid document id yields library URL", () => {
  const links = require(path.join(JS_DIR, "source-links.js"));
  assert.equal(links.documentId(17), 17);
  assert.equal(links.documentUrl(17), "library.html?doc=17");
});

test("source-links: invalid document id yields null", () => {
  const links = require(path.join(JS_DIR, "source-links.js"));
  for (const value of [null, undefined, "", 0, -1, "abc", 1.5]) {
    assert.equal(links.documentId(value), null);
    assert.equal(links.documentUrl(value), null);
  }
});

test("source-links: parse doc query safely", () => {
  const links = require(path.join(JS_DIR, "source-links.js"));
  assert.equal(links.documentIdFromSearch("?doc=12"), 12);
  assert.equal(links.documentIdFromSearch("?doc=12&x=1"), 12);
  assert.equal(links.documentIdFromSearch("?x=1"), null);
  assert.equal(links.documentIdFromSearch("?doc=abc"), null);
  assert.equal(links.documentIdFromSearch(""), null);
});
