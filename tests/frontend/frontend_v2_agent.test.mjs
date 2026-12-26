// 新前端 Agent：审批列表/处理、运行历史/统计/继续执行、可读步骤。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const PAGE = path.join(ROOT, "frontend-v2", "src", "pages", "AgentPage.tsx");
const DIR = path.join(ROOT, "frontend-v2", "src", "pages", "agent");

test("frontend-v2: Agent 页接入待审批列表、允许/拒绝与运行历史", () => {
    const page = fs.readFileSync(PAGE, "utf8");
    const approvals = fs.readFileSync(path.join(DIR, "ApprovalsPanel.tsx"), "utf8");
    const history = fs.readFileSync(path.join(DIR, "RunHistory.tsx"), "utf8");
    assert.match(page, /ApprovalsPanel/);
    assert.match(page, /RunHistory/);
    assert.match(page, /fetchSpaces/);
    assert.match(page, /space_id: selectedSpace/);
    assert.match(page, /Ctrl \/ ⌘ \+ Enter/);
    assert.match(approvals, /\/agent\/approvals\?status=pending&limit=20/);
    assert.match(approvals, /\/agent\/approvals\/\$\{approval\.id\}/);
    assert.match(approvals, /\{ approved \}/);
    assert.match(approvals, /允许执行/);
    assert.match(approvals, /拒绝/);
    assert.match(history, /\/agent\/runs\/stats/);
    assert.match(history, /\/agent\/runs\?\$\{params\.toString\(\)\}/);
    assert.match(history, /按运行状态筛选/);
    assert.match(history, /按 Agent 角色筛选/);
});

test("frontend-v2: Agent 运行详情、继续执行与步骤可读化", () => {
    const page = fs.readFileSync(PAGE, "utf8");
    const steps = fs.readFileSync(path.join(DIR, "StepCard.tsx"), "utf8");
    assert.match(page, /\/agent\/runs\/\$\{runId\}/);
    assert.match(page, /\/agent\/runs\/\$\{continueRun\.id\}\/continue/);
    assert.match(page, /继续执行这条运行/);
    assert.match(page, /补充要求（可选）/);
    assert.match(page, /执行轨迹/);
    assert.match(page, /待确认工具调用/);
    assert.match(steps, /FIELD_LABELS/);
    assert.match(steps, /思考/);
    assert.match(steps, /观察/);
    assert.match(steps, /工具/);
    assert.doesNotMatch(steps, /JSON\.stringify\(step, null, 2\)/);
});
