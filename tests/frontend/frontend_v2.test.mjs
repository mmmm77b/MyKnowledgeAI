// 新前端（frontend-v2）脚手架：Vite + React + Tailwind + 生成式 API + 三栏知识库。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const V2 = path.join(ROOT, "frontend-v2");
const DIST = path.join(ROOT, "frontend", "v2");

test("frontend-v2: Vite + React + Tailwind + 生成式 API 依赖", () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(V2, "package.json"), "utf8"));
    assert.match(pkg.scripts.build, /vite build/);
    assert.ok(pkg.dependencies.react && pkg.dependencies["@tanstack/react-query"]);
    assert.ok(pkg.dependencies["react-router-dom"] && pkg.dependencies["openapi-fetch"]);
    assert.ok(pkg.devDependencies.vite && pkg.devDependencies.tailwindcss);
    assert.ok(pkg.scripts["gen:api"].includes("openapi-typescript"));
});

test("frontend-v2: 构建产物带 hash，旧前端不被替换", () => {
    const built = fs.readFileSync(path.join(DIST, "index.html"), "utf8");
    assert.match(built, /assets\/index-[A-Za-z0-9_-]+\.js/);
    assert.match(built, /assets\/index-[A-Za-z0-9_-]+\.css/);
    assert.doesNotMatch(built, /v=75/);
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "library.html")));
    assert.ok(fs.existsSync(path.join(ROOT, "frontend", "index.html")));
});

test("frontend-v2: 路由/导航由配置驱动，知识库页用 Query + URL 状态 + Tabs", () => {
    const app = fs.readFileSync(path.join(V2, "src", "App.tsx"), "utf8");
    const nav = fs.readFileSync(path.join(V2, "src", "app", "nav.ts"), "utf8");
    const page = fs.readFileSync(path.join(V2, "src", "pages", "KnowledgePage.tsx"), "utf8");
    const client = fs.readFileSync(path.join(V2, "src", "api", "client.ts"), "utf8");
    const schema = fs.readFileSync(path.join(V2, "src", "api", "schema.d.ts"), "utf8");
    assert.match(app, /QueryClientProvider/);
    assert.match(app, /createHashRouter/);
    for (const page of ["Knowledge", "Chat", "Hotspots", "Learning", "Agent", "Automations", "Sources", "Notifications", "Settings", "Admin"]) {
        assert.match(app, new RegExp(page + "Page"));
    }
    assert.match(nav, /NAV_ITEMS/);
    assert.match(client, /createClient<paths>/);
    assert.match(schema, /"\/documents"/);
    assert.match(page, /useQuery\(/);
    assert.match(page, /useSearchParams/);
    assert.match(page, /Tabs\.Root/);
    assert.match(page, /MarkdownContent/);
});
