// 知识库首页减法改版：主区域只留搜索 → 添加内容 → 文档列表；管理项折叠到高级管理。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "library.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "library.js"), "utf8");

test("library.html: 首页按 搜索→添加内容→召回测试→向知识库提问→高级管理→文档列表 排序", () => {
    const order = ['id="q"', 'id="kb-add-panel"', 'id="kb-recall-panel"', 'id="kb-ask-panel"', 'id="kb-advanced-panel"', 'id="list"']
        .map(function (s) { return html.indexOf(s); });
    assert.ok(order.every(function (n) { return n > 0; }), "缺少关键区块");
    assert.deepEqual([...order].sort(function (a, b) { return a - b; }), order);
});

test("library.html: 添加内容默认开，召回测试/高级管理默认折叠", () => {
    assert.match(html, /<details id="kb-add-panel" class="kb-fold" open>/);
    assert.match(html, /<details id="kb-recall-panel" class="kb-fold">/);
    assert.match(html, /<details id="kb-advanced-panel" class="kb-fold">/);
    assert.match(html, /<summary>⚙ 高级管理/);
    assert.match(html, /id="recall-topk"/);
    assert.match(html, />召回测试<\/button>/);
});

test("library.js: 召回测试读 top_k、展示分数，并用 v72", () => {
    assert.match(html, /<script src="js\/library\.js\?v=72"><\/script>/);
    assert.match(js, /document\.getElementById\("recall-topk"\)/);
    assert.match(js, /item\.score\.toFixed\(4\)/);
});

test("library.js: 文档详情支持懒加载 chunk 预览（kotaemon / WeKnora 式）", () => {
    assert.match(js, /renderChunks\(detail, data\);/);
    assert.match(js, /\/documents\/" \+ data\.id \+ "\/chunks"/);
    assert.match(js, /details\.id = "chunk-view"/);
    assert.match(js, /分块 #/);
});

test("library.js: 向知识库提问支持勾选文档 document_ids source scope", () => {
    assert.match(html, /id="kb-ask-panel"/);
    assert.match(html, /id="kb-ask-input"/);
    assert.match(html, /id="kb-ask-btn"/);
    assert.match(js, /payload\.document_ids = \[\.\.\.SELECTED\]/);
    assert.match(js, /function kbAskScopeText/);
    assert.match(js, /API \+ "\/chat"/);
});

test("library: 顶部知识库健康度行加载 /knowledge/health", () => {
    assert.match(html, /id="kb-health"/);
    assert.match(js, /async function loadKbHealth/);
    assert.match(js, /API \+ "\/knowledge\/health"/);
    assert.match(js, /loadKbHealth\(\);/);
});

test("library: 缺向量时可一键补算（复用 /db/reindex-vectors）", () => {
    assert.match(html, /id="kb-health-reindex"/);
    assert.match(js, /kbHealthReindex\.addEventListener/);
    assert.match(js, /API \+ "\/db\/reindex-vectors\?limit=100"/);
});

test("library: 健康度问题明细展示 warning / 分析失败 / 缺向量文档", () => {
    assert.match(html, /id="kb-health-detail"/);
    assert.match(html, /id="kb-health-detail-body"/);
    assert.match(js, /function renderKbHealthIssues/);
    assert.match(js, /d\.warning_items/);
    assert.match(js, /d\.failed_items/);
    assert.match(js, /d\.missing_vector_items/);
});

test("library.js: 知识库问答引用 [n] 可点击高亮对应来源", () => {
    assert.match(js, /function renderAnswerWithCitations/);
    assert.match(js, /className = "citation-ref"/);
    assert.match(js, /kb-ask-source-/);
    assert.match(js, /citation-target/);
    assert.match(html, /\.citation-ref/);
});

test("library: 每轮抓取→知识库账本面板读 /crawl/runs", () => {
    assert.match(html, /id="kb-crawl-runs-panel"/);
    assert.match(html, /id="kb-crawl-runs-body"/);
    assert.match(js, /async function loadCrawlRuns/);
    assert.match(js, /API \+ "\/crawl\/runs\?limit=10"/);
    assert.match(js, /loadCrawlRuns\(\);/);
});
