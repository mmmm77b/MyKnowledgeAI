// 新前端数据源：采集源直连空间编辑、监视同步历史与停止监视。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FILE = path.join(ROOT, "frontend-v2", "src", "pages", "SourcesPage.tsx");

test("frontend-v2: 采集源可编辑直连知识空间（不直连/未分组/各空间）", () => {
    const src = fs.readFileSync(FILE, "utf8");
    assert.match(src, /changeSourceSpace/);
    assert.match(src, /apiSend\(`\/sources\/\$\{source\.id\}`, 'PUT', \{ \.\.\.source, kb_space_id: kbSpaceId \}\)/);
    assert.match(src, /不直连（只进热点候选池）/);
    assert.match(src, /直连知识库/);
    assert.match(src, /allSpaces\.map/);
    assert.match(src, /kbSpaceId === null/);
});

test("frontend-v2: 监视记录展示同步历史，停止操作使用确认弹层", () => {
    const src = fs.readFileSync(FILE, "utf8");
    assert.match(src, /\/watches\/\$\{watchId\}\/runs\?limit=20/);
    assert.match(src, /function WatchRuns/);
    assert.match(src, /同步历史/);
    assert.match(src, /watchRunStatus/);
    assert.match(src, /apiSend\(`\/watches\/\$\{w\.id\}`, 'DELETE'\)/);
    assert.match(src, /ConfirmDialog/);
    assert.match(src, /停止监视/);
    assert.doesNotMatch(src, /removeWatch/);
});
