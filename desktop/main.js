// MyKnowledgeAI 桌面端主进程（Electron）
//
// 职责：
// 1. 启动本地后端（开发态 = 项目 .venv 的 python -m uvicorn；打包后 = 内置的 PyInstaller 后端 exe）
// 2. 起一个本地静态服务器（服务 frontend/）+ /api 反向代理到后端（解决跨域 + 同源探测）
// 3. 独立窗口（无浏览器壳）、托盘图标、最小化到托盘、系统通知、拖拽上传、全局快捷键、开机自启
// 4. 数据目录：开发态 = 项目 data/；打包后 = %APPDATA%\MyKnowledgeAI\data
//    （不放在安装目录旁 —— 卸载/升级安装目录时数据会被删掉）；可用 MKAI_DATA_DIR 覆盖
//    兼容老版本：安装目录旁已有 data/knowledge.db → 继续用它

const {
  app, BrowserWindow, Tray, Menu, Notification, ipcMain, shell,
  dialog, globalShortcut, nativeImage,
} = require("electron");
const path = require("path");
const fs = require("fs");
const http = require("http");
const net = require("net");
const { spawn } = require("child_process");

const isDev = !app.isPackaged;
const projectRoot = path.resolve(__dirname, "..");
const frontendDir = isDev
  ? path.join(projectRoot, "frontend")
  : path.join(process.resourcesPath, "frontend");

let DATA_DIR = "";   // 在 app.whenReady() 里解析（app.getPath 要在 ready 后）

function resolveDataDir() {
  if (process.env.MKAI_DATA_DIR) return process.env.MKAI_DATA_DIR;
  if (isDev) return path.join(projectRoot, "data");
  // 兼容老版本：安装目录旁已经有数据库 → 继续用它（避免升级后「数据不见了」）
  const legacy = path.join(path.dirname(app.getPath("exe")), "data");
  if (fs.existsSync(path.join(legacy, "knowledge.db"))) return legacy;
  // 默认：用户数据目录（%APPDATA%\MyKnowledgeAI\data），卸载不删
  return path.join(app.getPath("userData"), "data");
}

let mainWindow = null;
let tray = null;
let backendProc = null;
let staticServer = null;
let backendPort = 0;
let staticPort = 0;
let ollamaUp = false;
let lastNotifId = null;
let isQuitting = false;
let notifTimer = null;

// ------------------------------------------------------------------ 工具

function log(...args) {
  const line = `[${new Date().toISOString()}] ${args.map(String).join(" ")}`;
  console.log(line);
  try {
    fs.mkdirSync(path.join(DATA_DIR, "logs"), { recursive: true });
    fs.appendFileSync(path.join(DATA_DIR, "logs", "desktop.log"), line + "\n");
  } catch (_) { /* 日志失败不影响主流程 */ }
}

function isPortFree(port) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once("error", () => resolve(false));
    srv.once("listening", () => srv.close(() => resolve(true)));
    srv.listen(port, "127.0.0.1");
  });
}

async function pickBackendPort() {
  if (await isPortFree(8000)) return 8000;
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

function httpGetJson(url, timeoutMs = 2000) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => {
        try { resolve(JSON.parse(body)); } catch (e) { reject(e); }
      });
    });
    req.on("timeout", () => { req.destroy(new Error("timeout")); });
    req.on("error", reject);
  });
}

// ------------------------------------------------------------------ 本地静态服务器 + /api 代理

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
  ".ico": "image/x-icon", ".woff2": "font/woff2",
};

function proxyToBackend(req, res, targetPath) {
  const headers = Object.assign({}, req.headers, {
    host: `127.0.0.1:${backendPort}`,
  });
  const proxyReq = http.request(
    { host: "127.0.0.1", port: backendPort, path: targetPath, method: req.method, headers },
    (proxyRes) => {
      res.writeHead(proxyRes.statusCode || 502, proxyRes.headers);
      proxyRes.pipe(res);
    }
  );
  proxyReq.on("error", (err) => {
    try {
      res.writeHead(502, { "Content-Type": "application/json; charset=utf-8" });
      res.end(JSON.stringify({ detail: "后端未就绪：" + err.message }));
    } catch (_) {}
  });
  req.on("aborted", () => proxyReq.destroy());
  req.pipe(proxyReq);
}

function startStaticServer() {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const url = new URL(req.url, "http://127.0.0.1");
      if (url.pathname.startsWith("/api/")) {
        proxyToBackend(req, res, url.pathname.slice(4) + url.search);
        return;
      }
      let rel = decodeURIComponent(url.pathname);
      if (rel === "/") rel = "/index.html";
      const filePath = path.normalize(path.join(frontendDir, rel));
      if (!filePath.startsWith(frontendDir)) {
        res.writeHead(403); res.end(); return;
      }
      fs.readFile(filePath, (err, data) => {
        if (err) { res.writeHead(404); res.end("not found"); return; }
        res.writeHead(200, {
          "Content-Type": MIME[path.extname(filePath).toLowerCase()] || "application/octet-stream",
          "Cache-Control": "no-store",
        });
        res.end(data);
      });
    });
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      staticPort = server.address().port;
      staticServer = server;
      resolve(staticPort);
    });
  });
}

// ------------------------------------------------------------------ 启动后端

function startBackend() {
  const env = Object.assign({}, process.env, {
    MKAI_DATA_DIR: DATA_DIR,
    MKAI_PORT: String(backendPort),
    PYTHONUNBUFFERED: "1",
    PYTHONIOENCODING: "utf-8",
  });

  let cmd, args, cwd;
  if (isDev) {
    const py = path.join(projectRoot, ".venv", "Scripts", "python.exe");
    cmd = fs.existsSync(py) ? py : "python";
    args = ["-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
            "--port", String(backendPort)];
    cwd = projectRoot;
  } else {
    // PyInstaller --onedir 产物：backend/MyKnowledgeAI-backend/MyKnowledgeAI-backend.exe
    cmd = path.join(process.resourcesPath, "backend", "MyKnowledgeAI-backend",
                    "MyKnowledgeAI-backend.exe");
    args = [];
    cwd = path.dirname(cmd);
  }

  log("启动后端:", cmd, args.join(" "), "cwd=", cwd, "data=", DATA_DIR);
  backendProc = spawn(cmd, args, { cwd, env, windowsHide: true });

  fs.mkdirSync(path.join(DATA_DIR, "logs"), { recursive: true });
  const logFile = path.join(DATA_DIR, "logs", "backend.log");
  const stream = fs.createWriteStream(logFile, { flags: "a" });
  backendProc.stdout.on("data", (d) => stream.write(d));
  backendProc.stderr.on("data", (d) => stream.write(d));
  backendProc.on("exit", (code) => log("后端退出，code=", code));
  backendProc.on("error", (err) => log("后端启动失败:", err.message));
}

async function waitForBackend(timeoutMs = 90000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const h = await httpGetJson(`http://127.0.0.1:${backendPort}/health`, 1500);
      if (h && h.status === "ok") return true;
    } catch (_) { /* 还没起来 */ }
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

async function checkOllama() {
  const host = (process.env.OLLAMA_HOST || "http://127.0.0.1:11434").replace(/\/$/, "");
  try {
    await httpGetJson(host + "/api/tags", 1500);
    ollamaUp = true;
  } catch (_) {
    ollamaUp = false;
  }
  updateTray();
  return ollamaUp;
}

// 没装/没起 Ollama 时的首次引导：说明离线降级 + 一键打开下载页
function showOllamaGuide() {
  const choice = dialog.showMessageBoxSync({
    type: "info",
    title: "MyKnowledgeAI · 未检测到 Ollama",
    message: "没有检测到本地 Ollama（AI 模型服务）",
    detail:
      "现在会进入「离线模式」：检索、知识库、笔记、热点照常可用，\n" +
      "但 AI 问答会降级为「检索结果直出」，不会生成回答。\n\n" +
      "想用 AI 问答：\n" +
      "1. 去 ollama.com 下载并安装 Ollama\n" +
      "2. 装完执行：ollama pull qwen3:8b  和  ollama pull bge-m3\n" +
      "3. 重启 MyKnowledgeAI\n\n" +
      "是否打开 Ollama 下载页？",
    buttons: ["打开下载页", "先这样用（离线模式）"],
    defaultId: 0,
    cancelId: 1,
  });
  if (choice === 0) shell.openExternal("https://ollama.com/download");
}

// ------------------------------------------------------------------ 窗口 / 托盘 / 通知

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    title: "MyKnowledgeAI",
    icon: path.join(__dirname, "assets", "icon.png"),
    backgroundColor: "#ffffff",
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  mainWindow.loadURL(`http://127.0.0.1:${staticPort}/index.html`);
  mainWindow.once("ready-to-show", () => mainWindow.show());

  // 外部链接用系统浏览器打开，不在应用内跳走
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url) && !url.startsWith(`http://127.0.0.1:${staticPort}`)) {
      shell.openExternal(url);
      return { action: "deny" };
    }
    return { action: "allow" };
  });

  // 关闭 = 最小化到托盘（真正退出走托盘菜单 / Ctrl+Q）
  mainWindow.on("close", (e) => {
    if (!isQuitting) {
      e.preventDefault();
      mainWindow.hide();
      if (tray) {
        try { tray.displayBalloon({ title: "MyKnowledgeAI", content: "已最小化到托盘，点击图标恢复" }); } catch (_) {}
      }
    }
  });
}

function updateTray() {
  if (!tray) return;
  tray.setToolTip(
    "MyKnowledgeAI" + (ollamaUp ? "" : " · 离线模式（未检测到 Ollama）")
  );
}

function createTray() {
  const iconPath = path.join(__dirname, "assets", "icon.png");
  let img = nativeImage.createFromPath(iconPath);
  if (img.isEmpty()) img = nativeImage.createEmpty();
  tray = new Tray(img.resize({ width: 16, height: 16 }));
  tray.setToolTip("MyKnowledgeAI");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "显示主窗口", click: showWindow },
    { type: "separator" },
    { label: "打开数据目录", click: () => shell.openPath(DATA_DIR) },
    {
      label: "开机自启",
      type: "checkbox",
      checked: app.getLoginItemSettings().openAtLogin,
      click: (item) => app.setLoginItemSettings({ openAtLogin: item.checked }),
    },
    { type: "separator" },
    {
      label: "状态：" + (ollamaUp ? "Ollama 已连接" : "离线模式（未检测到 Ollama）"),
      enabled: false,
    },
    { type: "separator" },
    { label: "退出", click: () => { isQuitting = true; app.quit(); } },
  ]));
  tray.on("click", showWindow);
}

function showWindow() {
  if (!mainWindow) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}

function notify(title, body) {
  if (!Notification.isSupported()) return;
  const n = new Notification({
    title: title || "MyKnowledgeAI",
    body: String(body || "").slice(0, 200),
    icon: path.join(__dirname, "assets", "icon.png"),
  });
  n.on("click", showWindow);
  n.show();
}

// 轮询后端站内通知：有新未读 → 系统通知
async function pollNotifications() {
  try {
    const data = await httpGetJson(`http://127.0.0.1:${backendPort}/notifications`, 3000);
    const list = (data && data.notifications) || [];
    if (list.length) {
      const newest = list[0];
      if (lastNotifId === null) {
        lastNotifId = newest.id;   // 首次只记基线，不弹历史
      } else if (newest.id > lastNotifId) {
        lastNotifId = newest.id;
        notify("MyKnowledgeAI 通知", newest.text);
      }
    }
  } catch (_) { /* 后端忙/未起，忽略 */ }
}

// ------------------------------------------------------------------ 拖拽上传（主进程代发）

async function uploadDroppedFiles(paths, token) {
  const out = [];
  for (const p of paths) {
    try {
      const buf = fs.readFileSync(p);
      const form = new FormData();
      form.append("file", new Blob([buf]), path.basename(p));
      const headers = {};
      if (token) headers.Authorization = "Bearer " + token;
      const resp = await fetch(`http://127.0.0.1:${backendPort}/documents/upload`, {
        method: "POST", body: form, headers,
      });
      const data = await resp.json().catch(() => ({}));
      out.push({
        name: path.basename(p), ok: resp.ok,
        message: resp.ok ? (data.message || "已上传") : (data.detail || ("HTTP " + resp.status)),
        document_id: data.document_id || null,
      });
    } catch (err) {
      out.push({ name: path.basename(p), ok: false, message: String(err.message || err) });
    }
  }
  return out;
}

// ------------------------------------------------------------------ 生命周期

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => showWindow());

  app.whenReady().then(async () => {
    DATA_DIR = resolveDataDir();
    log("desktop start, dev=", isDev, "data=", DATA_DIR);
    try {
      backendPort = await pickBackendPort();
      staticPort = await startStaticServer();
      startBackend();
      const ok = await waitForBackend();
      if (!ok) {
        log("后端启动超时");
        dialog.showErrorBox(
          "MyKnowledgeAI 启动失败",
          "后端服务没有在预期时间内就绪。\n请查看日志：" + path.join(DATA_DIR, "logs", "backend.log")
        );
      }
      await checkOllama();
      const offline = !ollamaUp;
      if (offline) {
        log("未检测到 Ollama：离线模式（检索/笔记可用，AI 问答降级为检索结果直出）");
        notify("MyKnowledgeAI · 离线模式",
               "未检测到本地 Ollama：AI 问答会降级为检索结果直出，检索/笔记/热点仍可用。");
      }
      createWindow();
      createTray();
      pollNotifications();
      notifTimer = setInterval(pollNotifications, 25000);
      if (offline) showOllamaGuide();   // 窗口出来后再弹引导，不挡主界面

      // 全局快捷键：Ctrl+Shift+Space 唤起并聚焦提问框
      try {
        globalShortcut.register("CommandOrControl+Shift+Space", () => {
          showWindow();
          if (mainWindow) mainWindow.webContents.send("desktop:focus-question");
        });
      } catch (e) { log("注册快捷键失败:", e.message); }

      // 菜单
      Menu.setApplicationMenu(Menu.buildFromTemplate([
        {
          label: "MyKnowledgeAI",
          submenu: [
            { label: "显示主窗口", accelerator: "CommandOrControl+Shift+M", click: showWindow },
            { label: "打开数据目录", click: () => shell.openPath(DATA_DIR) },
            { type: "separator" },
            { label: "重新加载", role: "reload" },
            { label: "开发者工具", role: "toggleDevTools" },
            { type: "separator" },
            { label: "退出", accelerator: "CommandOrControl+Q",
              click: () => { isQuitting = true; app.quit(); } },
          ],
        },
        { label: "编辑", submenu: [
          { role: "undo" }, { role: "redo" }, { type: "separator" },
          { role: "cut" }, { role: "copy" }, { role: "paste" }, { role: "selectAll" },
        ]},
      ]));
    } catch (err) {
      log("启动异常:", err && err.stack || err);
      dialog.showErrorBox("MyKnowledgeAI 启动失败", String(err && err.stack || err));
    }
  });

  app.on("window-all-closed", () => { /* 托盘常驻：不退出 */ });

  app.on("before-quit", () => {
    isQuitting = true;
    try { globalShortcut.unregisterAll(); } catch (_) {}
    if (notifTimer) clearInterval(notifTimer);
    if (staticServer) try { staticServer.close(); } catch (_) {}
    if (backendProc && !backendProc.killed) {
      try { backendProc.kill(); } catch (_) {}
      // Windows：兜底杀进程树
      if (process.platform === "win32" && backendProc.pid) {
        try { spawn("taskkill", ["/pid", String(backendProc.pid), "/T", "/F"], { windowsHide: true }); } catch (_) {}
      }
    }
  });

  // IPC
  ipcMain.handle("desktop:upload-files", async (_e, paths, token) => {
    return uploadDroppedFiles(paths || [], token || "");
  });
  ipcMain.handle("desktop:status", async () => ({
    ollama: ollamaUp, backendPort, staticPort, dataDir: DATA_DIR,
    version: app.getVersion(), isDev,
  }));
}
