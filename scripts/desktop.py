"""Windows 桌面启动器：启动本地服务并打开默认浏览器（默认 React 新前端）。

双击项目根目录的「桌面启动.bat」即可使用。
命令行调试时可以加 --no-browser 只起服务。
"""

import argparse
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
BACKEND_PORT = 8000
FRONTEND_PORT = 5500
NEW_FRONTEND_URL = f"http://127.0.0.1:{FRONTEND_PORT}/v2/index.html#/knowledge"
LEGACY_URL = f"http://127.0.0.1:{FRONTEND_PORT}/index.html"
FRONTEND_URL = NEW_FRONTEND_URL


def port_open(port, host="127.0.0.1", timeout=0.3):
    with socket.socket() as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def ollama_running():
    """Ollama 没起也不影响开页面，只是问答会失败，所以只提示不阻塞。"""
    return port_open(11434)


def main():
    parser = argparse.ArgumentParser(description="MyKnowledgeAI 桌面启动器")
    parser.add_argument("--no-browser", action="store_true", help="只启动服务，不打开浏览器")
    args = parser.parse_args()

    if not PYTHON.exists():
        print("未找到 .venv 虚拟环境。")
        print("请先按 README 的「快速开始」执行：python -m venv .venv 然后 pip install -r requirements.txt")
        input("按回车退出...")
        return 1

    services = []
    try:
        # 已经在跑就复用，不重复启动
        if port_open(BACKEND_PORT):
            print(f"后端已在运行（:{BACKEND_PORT}），跳过启动。")
        else:
            print(f"启动后端（:{BACKEND_PORT}）…")
            services.append(subprocess.Popen(
                [str(PYTHON), "-m", "uvicorn", "backend.main:app",
                 "--host", "127.0.0.1", "--port", str(BACKEND_PORT)],
                cwd=ROOT,
            ))

        if port_open(FRONTEND_PORT):
            print(f"前端已在运行（:{FRONTEND_PORT}），跳过启动。")
        else:
            print(f"启动前端（:{FRONTEND_PORT}）…")
            services.append(subprocess.Popen(
                [str(PYTHON), "-m", "http.server", str(FRONTEND_PORT),
                 "--bind", "127.0.0.1", "--directory", str(ROOT / "frontend")],
                cwd=ROOT,
            ))

        for _ in range(60):
            if port_open(BACKEND_PORT) and port_open(FRONTEND_PORT):
                break
            time.sleep(0.5)
        else:
            print("服务启动超时。请检查 8000 / 5500 端口是否被占用，或依赖是否装全。")
            input("按回车退出...")
            return 1

        if not ollama_running():
            print("提示：没有检测到 Ollama（:11434）。页面能打开，但问答和收录会失败。")
            print("      启动方式：另开一个窗口执行 ollama serve")

        if not args.no_browser:
            webbrowser.open(FRONTEND_URL)

        print()
        print("已就绪：")
        print(f"  新前端工作台 {FRONTEND_URL}")
        print(f"  旧版问答     {LEGACY_URL}")
        print(f"  旧版知识库   http://127.0.0.1:{FRONTEND_PORT}/library.html")
        print(f"  热点榜       http://127.0.0.1:{FRONTEND_PORT}/hotspots.html")
        print()
        print("关闭此窗口或按 Ctrl+C 会停止本次启动的服务。")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n正在关闭本次启动的服务…")
    finally:
        for process in services:
            process.terminate()
        for process in services:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
