"""桌面端打包后的后端入口：PyInstaller 打的 exe 从这个文件启动。

Electron 主进程会传环境变量：
- MKAI_DATA_DIR  数据目录（项目 data/ 或安装目录旁 data/）
- MKAI_PORT      后端监听端口（Electron 选的空闲端口）

开发态（没打包）不走这里 —— 直接 .venv 的 python -m uvicorn。
"""

import os
import sys
from pathlib import Path

# 让 backend 包可被导入（PyInstaller 打包后 sys.path 里已有，但源码运行时需要）
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from backend.main import app  # noqa: E402


def main():
    host = os.environ.get("MKAI_HOST", "127.0.0.1")
    port = int(os.environ.get("MKAI_PORT", "8000"))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
