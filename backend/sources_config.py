"""采集源配置的读写：校验 + 原子写入。

data/sources.json 是唯一事实来源，前端改的就是这个文件。
写入用"临时文件 + 替换"，避免写一半断电把配置搞坏。
"""

import json
import os
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
from backend.database import DATA_DIR
CONFIG_PATH = DATA_DIR / "sources.json"
BACKUP_PATH = DATA_DIR / "sources.json.bak"

# 已实现的适配器，前后端共用这份清单
IMPLS = {
    "rss": "RSS/Atom 订阅源",
    "hn_algolia": "Hacker News API",
    "csdn_hot": "CSDN 热榜 API",
    "arxiv_api": "arXiv API",
    "html_list": "HTML 列表页",
    "github_trending": "GitHub Trending",
}

# 每个 impl 必须提供的字段
REQUIRED = {
    "rss": ("url",),
    "html_list": ("url",),
    "hn_algolia": (),
    "csdn_hot": (),
    "arxiv_api": (),
    "github_trending": ("url",),
}

ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{2,40}$")


DEFAULT_CONFIG = {
    "settings": {
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "timeout_seconds": 12,
    },
    "sources": [
        {
            "id": "hn",
            "name": "Hacker News",
            "weight": 1.0,
            "enabled": True,
            "backends": [
                {"impl": "hn_algolia", "priority": 1, "query": "AI", "days": 3, "hits": 50}
            ],
        }
    ],
}


def load():
    """读配置。文件不存在（新装/打包后的全新数据目录）→ 返回默认配置并落盘。"""
    if not CONFIG_PATH.exists():
        try:
            save(DEFAULT_CONFIG)
        except Exception:
            pass
        return json.loads(json.dumps(DEFAULT_CONFIG))
    with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def save(config):
    """先校验，再原子写。校验不过直接抛 ValueError，前端会拿到 400。"""
    validate(config)

    if CONFIG_PATH.exists():
        try:
            BACKUP_PATH.write_text(
                CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8"
            )
        except OSError:
            pass

    temp_path = CONFIG_PATH.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temp_path, CONFIG_PATH)


def validate(config):
    if not isinstance(config, dict):
        raise ValueError("配置必须是一个对象")

    settings = config.get("settings", {})
    if not isinstance(settings, dict):
        raise ValueError("settings 必须是对象")

    sources = config.get("sources")
    if not isinstance(sources, list):
        raise ValueError("sources 必须是数组")
    if not sources:
        raise ValueError("至少要保留一个源")

    seen = set()
    for index, source in enumerate(sources, start=1):
        if not isinstance(source, dict):
            raise ValueError(f"第 {index} 个源必须是对象")

        source_id = source.get("id")
        if not isinstance(source_id, str) or not ID_PATTERN.match(source_id):
            raise ValueError(
                f"第 {index} 个源的 id 非法：{source_id!r}"
                "（2-40 位，只能是字母、数字、下划线、短横线）"
            )
        if source_id in seen:
            raise ValueError(f"源 id 重复：{source_id}")
        seen.add(source_id)

        if not str(source.get("name") or "").strip():
            raise ValueError(f"源 {source_id} 缺少 name")

        weight = source.get("weight", 1.0)
        if not isinstance(weight, (int, float)) or not (0 < float(weight) <= 10):
            raise ValueError(f"源 {source_id} 的 weight 必须在 0 到 10 之间")

        backends = source.get("backends")
        if not isinstance(backends, list) or not backends:
            raise ValueError(f"源 {source_id} 至少要配置一个 backend")

        for order, backend in enumerate(backends, start=1):
            if not isinstance(backend, dict):
                raise ValueError(f"源 {source_id} 第 {order} 个后端必须是对象")

            impl = backend.get("impl")
            if impl not in IMPLS:
                raise ValueError(
                    f"源 {source_id} 第 {order} 个后端 impl 未知：{impl!r}，"
                    f"可选：{', '.join(sorted(IMPLS))}"
                )

            for field in REQUIRED.get(impl, ()):
                if not str(backend.get(field) or "").strip():
                    raise ValueError(f"源 {source_id} 的 {impl} 后端缺少 {field}")

            keywords = backend.get("keywords")
            if keywords is not None:
                if not isinstance(keywords, list) or not all(
                    isinstance(word, str) for word in keywords
                ):
                    raise ValueError(f"源 {source_id} 的 keywords 必须是字符串数组")


def find(config, source_id):
    for source in config.get("sources", []):
        if source.get("id") == source_id:
            return source
    return None


def upsert(config, payload):
    """有就整体替换，没有就追加。id 不允许通过 payload 改。"""
    source_id = payload.get("id")
    current = find(config, source_id)
    if current is None:
        config.setdefault("sources", []).append(payload)
        return "created"

    index = config["sources"].index(current)
    config["sources"][index] = payload
    return "updated"


def delete(config, source_id):
    remaining = [s for s in config.get("sources", []) if s.get("id") != source_id]
    if len(remaining) == len(config.get("sources", [])):
        return False
    config["sources"] = remaining
    return True


# 新增源时前端用的默认模板，避免用户面对空白 JSON
def template(impl):
    base = {"impl": impl, "priority": 1}
    if impl in ("rss", "html_list"):
        base["url"] = "https://example.com/feed"
    if impl == "hn_algolia":
        base.update({"query": "AI", "days": 3, "hits": 50})
    if impl == "csdn_hot":
        base.update({"page_size": 25, "pages": 2})
    if impl == "arxiv_api":
        base.update({"categories": ["cs.AI"], "max_results": 30})
    return base
