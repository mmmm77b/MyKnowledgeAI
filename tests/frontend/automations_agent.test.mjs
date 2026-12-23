// 定时任务 agent 类型静态回归：类型选项、占位文案、列表前缀与新建提示。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FRONTEND = path.join(ROOT, "frontend");
const html = fs.readFileSync(path.join(FRONTEND, "automations.html"), "utf8");
const js = fs.readFileSync(path.join(FRONTEND, "js", "automations.js"), "utf8");

test("automations.html: 提供 agent 类型选项并升级脚本到 v39", () => {
    assert.match(html, /<option value="agent">Agent 任务（自主调用工具）<\/option>/);
    assert.match(html, /<script src="js\/automations\.js\?v=39"><\/script>/);
    assert.match(html, /定时 Agent 任务/);
});

test("automations.js: agent 类型占位/列表文案/新建校验与提示", () => {
    assert.match(js, /const isAgent = kind === "agent";/);
    assert.match(js, /交给 Agent 的任务，比如「总结知识库里关于 RAG 的文章要点」/);
    assert.match(js, /a\.kind === "agent" \? "Agent 任务：" : ""/);
    assert.match(js, /a\.kind === "agent" \? "Agent 任务" : "RAG 问答"/);
    assert.match(js, /if \(kind !== "briefing" && !query\) \{/);
    assert.match(js, /kind === "agent" \? "请先填 Agent 任务内容" : "请先填问题"/);
    assert.match(js, /kind === "agent" \? "已新建定时 Agent 任务" : "已新建定时研究"/);
});
