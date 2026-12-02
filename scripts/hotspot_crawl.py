"""命令行抓取 AI 技术热点。

用法：
    python scripts/hotspot_crawl.py                 # 抓所有启用的源
    python scripts/hotspot_crawl.py --only hn,arxiv # 只抓指定的源
    python scripts/hotspot_crawl.py --health        # 只看各源健康状态
"""

import argparse
import json
import sys
from pathlib import Path

# 让脚本能 import 到项目里的 backend 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import hotspot
from backend.database import init_db


def main():
    parser = argparse.ArgumentParser(description="抓取 AI 技术热点")
    parser.add_argument("--only", default="", help="只抓这些源，逗号分隔")
    parser.add_argument("--health", action="store_true", help="只打印健康状态")
    args = parser.parse_args()

    init_db()

    if args.health:
        print(json.dumps(hotspot.list_source_health(), ensure_ascii=False, indent=2))
        return

    only = [item.strip() for item in args.only.split(",") if item.strip()] or None
    result = hotspot.crawl_all(only=only)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(hotspot.crawl_status(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
