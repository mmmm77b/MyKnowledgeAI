// 新前端热点：批量收录、粘贴正文兜底、抓取状态与今日简报。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const FILE = path.join(ROOT, "frontend-v2", "src", "pages", "more", "HotspotsPage.tsx");

test("frontend-v2: 热点支持抓取轮询、全选可见未收录与顺序批量收录", () => {
    const src = fs.readFileSync(FILE, "utf8");
    assert.match(src, /\/hotspots\/refresh/);
    assert.match(src, /\/hotspots\/refresh\/status/);
    assert.match(src, /全选可见未收录/);
    assert.match(src, /收录选中 \$\{selectedVisible\.length\} 条/);
    assert.match(src, /runBatch/);
    assert.match(src, /for \(let index = 0; index < jobs\.length; index\+\+\)/);
    assert.match(src, /批量收录结束：成功 \$\{done\} 条，待粘贴正文 \$\{needsText\} 条，失败 \$\{failed\} 条/);
});

test("frontend-v2: 热点收录失败可粘贴正文兜底，并支持今日简报生成/保存", () => {
    const src = fs.readFileSync(FILE, "utf8");
    assert.match(src, /\/hotspots\/items\/\$\{item\.id\}\/ingest/);
    assert.match(src, /\/ingest\/status/);
    assert.match(src, /state\.needs_text/);
    assert.match(src, /粘贴正文/);
    assert.match(src, /自动抓取失败，请粘贴正文/);
    assert.match(src, /至少 80 字/);
    assert.match(src, /\/briefing\/daily\?hours=\$\{hours\}&limit=15/);
    assert.match(src, /\/briefing\/save/);
    assert.match(src, /保存到知识库/);
});
