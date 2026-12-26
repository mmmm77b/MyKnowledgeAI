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
    const page = [
        fs.readFileSync(path.join(V2, "src", "pages", "KnowledgePage.tsx"), "utf8"),
        fs.readFileSync(path.join(V2, "src", "pages", "knowledge", "components.tsx"), "utf8"),
    ].join("\n");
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

test("frontend-v2: 登录/注册/会话守卫与统一 Cookie API 层", () => {
    const app = fs.readFileSync(path.join(V2, "src", "App.tsx"), "utf8");
    const auth = fs.readFileSync(path.join(V2, "src", "auth", "AuthProvider.tsx"), "utf8");
    const guard = fs.readFileSync(path.join(V2, "src", "app", "RequireAuth.tsx"), "utf8");
    const login = fs.readFileSync(path.join(V2, "src", "pages", "LoginPage.tsx"), "utf8");
    const client = fs.readFileSync(path.join(V2, "src", "api", "client.ts"), "utf8");
    assert.match(app, /AuthProvider/);
    assert.match(app, /RequireAuth/);
    assert.match(app, /LoginPage/);
    assert.match(guard, /Navigate to="\/login"/);
    assert.match(auth, /\/auth\/status/);
    assert.match(auth, /\/auth\/me/);
    assert.match(auth, /\/auth\/login/);
    assert.match(auth, /\/auth\/register/);
    assert.match(auth, /\/auth\/logout/);
    assert.match(auth, /setUnauthorizedHandler/);
    assert.match(login, /PasswordInput/);
    assert.match(login, /autoComplete="username"/);
    assert.match(client, /credentials: 'include'/);
    assert.match(client, /response\.status === 401/);
});

test("frontend-v2: 大型页面已拆入 feature 目录，MorePages 保持兼容导出", () => {
    for (const file of [
        ["pages", "more", "HotspotsPage.tsx"],
        ["pages", "more", "NotificationsPage.tsx"],
        ["pages", "more", "AdminPage.tsx"],
        ["pages", "settings", "SettingsPage.tsx"],
        ["pages", "knowledge", "components.tsx"],
    ]) {
        assert.ok(fs.existsSync(path.join(V2, "src", ...file)), file.join("/"));
    }
    const more = fs.readFileSync(path.join(V2, "src", "pages", "MorePages.tsx"), "utf8");
    assert.match(more, /export \{ HotspotsPage \}/);
    assert.match(more, /export \{ AdminPage \}/);
    const settings = fs.readFileSync(path.join(V2, "src", "pages", "SettingsPage.tsx"), "utf8");
    assert.match(settings, /export \{ SettingsPage \}/);
});
