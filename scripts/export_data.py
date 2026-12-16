"""命令行导出知识库（JSON / Markdown）到 data/backups/。

用法：
    .venv\\Scripts\\python.exe scripts\\export_data.py            # 导出 json + md
    .venv\\Scripts\\python.exe scripts\\export_data.py --json     # 只 json
    .venv\\Scripts\\python.exe scripts\\export_data.py --md       # 只 md
    .venv\\Scripts\\python.exe scripts\\export_data.py --out D:\\somewhere
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import export_data


def main():
    parser = argparse.ArgumentParser(description="导出 MyKnowledgeAI 知识库")
    parser.add_argument("--json", action="store_true", help="导出 JSON")
    parser.add_argument("--md", action="store_true", help="导出 Markdown")
    parser.add_argument("--out", default=str(ROOT / "data" / "backups"), help="输出目录")
    args = parser.parse_args()

    do_json = args.json or not args.md
    do_md = args.md or not args.json

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    if do_json:
        target = out_dir / f"export-{stamp}.json"
        target.write_text(
            json.dumps(export_data.export_json(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("JSON 已导出：", target)

    if do_md:
        target = out_dir / f"export-{stamp}.md"
        target.write_text(export_data.export_markdown(), encoding="utf-8")
        print("Markdown 已导出：", target)


if __name__ == "__main__":
    main()
