"""Windows 桌面启动器：启动本地服务并打开默认浏览器。"""

import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
FRONTEND_URL = "http://127.0.0.1:5500/index.html"


def port_open(port):
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def main():
    if not PYTHON.exists():
        print("未找到项目虚拟环境，请先按 README 安装依赖。")
        input("按回车退出...")
        return 1

    services = []
    try:
        if not port_open(8000):
            services.append(subprocess.Popen(
                [str(PYTHON), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000"],
                cwd=ROOT,
            ))
        if not port_open(5500):
            services.append(subprocess.Popen(
                [str(PYTHON), "-m", "http.server", "5500", "--bind", "127.0.0.1", "--directory", str(ROOT / "frontend")],
                cwd=ROOT,
            ))

        for _ in range(60):
            if port_open(8000) and port_open(5500):
                break
            time.sleep(0.5)
        else:
            print("服务启动超时。请检查端口 8000、5500 是否被占用，以及依赖是否安装完整。")
            input("按回车退出...")
            return 1

        webbrowser.open(FRONTEND_URL)
        print("MyKnowledgeAI 已在浏览器打开。关闭此窗口会停止本次启动的服务。")
        print("按 Ctrl+C 可退出。")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("正在关闭本次启动的服务…")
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
