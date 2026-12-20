// MyKnowledgeAI 桌面端 preload：给前端页面注入桌面能力（contextBridge）
//
// 前端页面（frontend/js/shell.js）会优先读 window.MKAI_API_BASE。
// 主进程的静态服务器把同源 /api 反向代理到后端，shell.js 的同源探测会得到 "/api"，
// 所以前端所有 fetch 都走同源，不需要关心后端端口，也避免 CORS。

const { contextBridge, ipcRenderer, webUtils } = require("electron");

try {
  localStorage.removeItem("mkai_api");   // 清掉可能残留的覆盖
} catch (_) {}
contextBridge.exposeInMainWorld("MKAI_API_BASE", "/api");

contextBridge.exposeInMainWorld("mkaiDesktop", {
  isDesktop: true,
  // 拖拽文件后：把文件路径交给主进程代发上传（渲染进程拿不到真实路径）
  uploadFiles: (paths, token) => ipcRenderer.invoke("desktop:upload-files", paths, token),
  // 状态：Ollama 是否在线 / 端口 / 数据目录 / 版本
  status: () => ipcRenderer.invoke("desktop:status"),
  // 把 File 对象转成路径（Electron 32+ 用 webUtils.getPathForFile）
  getPathForFile: (file) => {
    try { return webUtils.getPathForFile(file); } catch (_) { return ""; }
  },
});

// ------------------------------------------------------------------ 桌面交互（DOM 层）

function showToast(text) {
  const div = document.createElement("div");
  div.textContent = text;
  div.style.cssText =
    "position:fixed;left:50%;bottom:36px;transform:translateX(-50%);z-index:99999;" +
    "background:#1f2328;color:#fff;padding:10px 18px;border-radius:10px;font-size:13px;" +
    "box-shadow:0 4px 16px rgba(0,0,0,.2);max-width:70vw;";
  document.body.appendChild(div);
  setTimeout(() => div.remove(), 4000);
}

window.addEventListener("DOMContentLoaded", () => {
  // 1) 拖拽文件到窗口 → 直接上传到知识库
  const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
  window.addEventListener("dragover", (e) => {
    stop(e);
    document.body.style.outline = "2px dashed #1f2328";
    document.body.style.outlineOffset = "-6px";
  });
  window.addEventListener("dragleave", (e) => {
    if (e.relatedTarget === null) document.body.style.outline = "";
  });
  window.addEventListener("drop", async (e) => {
    stop(e);
    document.body.style.outline = "";
    const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
    if (!files.length) return;
    const paths = files.map((f) => {
      try { return webUtils.getPathForFile(f); } catch (_) { return ""; }
    }).filter(Boolean);
    if (!paths.length) return;
    showToast("正在上传 " + paths.length + " 个文件…");
    let token = "";
    try { token = localStorage.getItem("mkai_token") || ""; } catch (_) {}
    const results = await ipcRenderer.invoke("desktop:upload-files", paths, token);
    const ok = results.filter((r) => r.ok).length;
    showToast("上传完成：" + ok + "/" + results.length + " 个成功");
    // 如果在知识库页 → 刷新列表
    if (window.location.pathname.endsWith("library.html") && typeof window.load === "function") {
      try { window.load(); window.loadStats && window.loadStats(); } catch (_) {}
    }
  });

  // 2) 全局快捷键唤起后聚焦提问框
  ipcRenderer.on("desktop:focus-question", () => {
    const el = document.getElementById("question-input");
    if (el) { el.focus(); el.scrollIntoView({ block: "center" }); }
  });
});
