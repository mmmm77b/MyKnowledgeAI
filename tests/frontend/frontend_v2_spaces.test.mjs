// 新前端知识空间管理：CRUD、排序、归档、删除与文档移动。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SRC = path.join(ROOT, "frontend-v2", "src", "pages");

test("frontend-v2: 知识空间管理弹层覆盖新建/改名/排序/归档/删除", () => {
    const page = fs.readFileSync(path.join(SRC, "KnowledgePage.tsx"), "utf8");
    const dialog = fs.readFileSync(path.join(SRC, "knowledge", "SpaceManagerDialog.tsx"), "utf8");
    assert.match(page, /SpaceManagerDialog/);
    assert.match(page, /setShowSpaceManager/);
    assert.match(page, />\s*管理\s*</);
    assert.match(dialog, /apiSend\('\/spaces', 'POST'/);
    assert.match(dialog, /apiSend\(`\/spaces\/\$\{space\.id\}`, 'PATCH', \{ name:/);
    assert.match(dialog, /sort_order: i/);
    assert.match(dialog, /archived: next/);
    assert.match(dialog, /apiSend\(`\/spaces\/\$\{space\.id\}`, 'DELETE'\)/);
    assert.match(dialog, /onSpaceUnavailable/);
    assert.match(dialog, /移回「未分组」/);
    assert.match(dialog, /queryKey: \['spaces'\]/);
});

test("frontend-v2: 文档详情可修改所属知识空间并刷新列表/空间计数", () => {
    const components = fs.readFileSync(path.join(SRC, "knowledge", "components.tsx"), "utf8");
    assert.match(components, /\/documents\/\$\{detail\.id\}\/space/);
    assert.match(components, /所属知识空间/);
    assert.match(components, /changeSpace/);
    assert.match(components, /queryKey: \['spaces'\],\s*\n\s*queryFn: fetchSpaces/);
    assert.match(components, /space_id: spaceId/);
    assert.match(components, /所属空间已更新/);
});
