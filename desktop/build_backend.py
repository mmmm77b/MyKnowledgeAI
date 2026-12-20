"""打包脚本：把 Python 后端用 PyInstaller 打成 exe（供 Electron 打包进安装包）。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe desktop\\build_backend.py

产物：desktop/backend-dist/MyKnowledgeAI-backend/MyKnowledgeAI-backend.exe（+ _internal 依赖）
说明：用 --onedir（不是 onefile）——启动快、不容易被杀软误报。
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"
DIST = DESKTOP / "backend-dist"
BUILD = DESKTOP / "build" / "pyinstaller"

# 后端运行时用到的模块（显式列出，防止 PyInstaller 漏掉动态 import）
HIDDEN_IMPORTS = [
    "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto",
    "uvicorn.protocols", "uvicorn.protocols.http", "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan", "uvicorn.lifespan.on",
    "sqlite_vec", "langgraph", "mcp",
    "pdfplumber", "docx", "pypdf", "yt_dlp",
    "backend.main", "backend.mcp_server",
]


def main():
    DIST.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onedir",
        "--name", "MyKnowledgeAI-backend",
        "--distpath", str(DIST),
        "--workpath", str(BUILD),
        "--specpath", str(BUILD),
        "--paths", str(ROOT),
        "--hidden-import", "backend.main",
    ]
    for mod in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", mod]
    # sqlite-vec 的 dll 需要带上（vec0 扩展）
    try:
        import sqlite_vec
        sv_dir = Path(sqlite_vec.__file__).parent
        for dll in sv_dir.glob("*.dll"):
            cmd += ["--add-binary", f"{dll}{';'}sqlite_vec"]
    except Exception:
        pass
    # uvicorn 的配置文件/静态资源有时需要显式带
    try:
        import uvicorn
        uv_dir = Path(uvicorn.__file__).parent
        if uv_dir.exists():
            cmd += ["--collect-data", "uvicorn"]
    except Exception:
        pass

    cmd.append(str(DESKTOP / "backend_entry.py"))

    print("Running PyInstaller ...")
    result = subprocess.run(cmd)
    if result.returncode != 0:
        print("PyInstaller failed with code", result.returncode)
        return result.returncode
    exe = DIST / "MyKnowledgeAI-backend" / "MyKnowledgeAI-backend.exe"
    print("Backend exe:", exe, "exists=", exe.exists())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
