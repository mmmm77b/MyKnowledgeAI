"""应用设置（设置页可改的那几个开关/参数）：data/app_settings.json。

优先级：环境变量 > 文件 > 默认值。
- 检索：rerank 开关、语义分块开关
- 系统：限流次数 / 窗口

这样设置页改完立即生效（每次调用现读），不用重启、不用改环境变量。
"""

import json
import os
from pathlib import Path

from backend.database import DATA_DIR

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = DATA_DIR / "app_settings.json"


def load():
    try:
        if CONFIG_PATH.exists():
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def save(cfg: dict):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")


def _get(key, env, default):
    if env:
        return env
    v = load().get(key)
    return v if v is not None else default


def use_rerank():
    """是否开 LLM 重排。env MKAI_RERANK=0 可关；文件里 rerank=false 也可关。"""
    env = os.environ.get("MKAI_RERANK", "").strip()
    if env:
        return env != "0"
    v = load().get("rerank")
    return bool(v) if v is not None else True


def semantic_chunk():
    env = os.environ.get("MKAI_SEMANTIC_CHUNK", "").strip()
    if env:
        return env == "1"
    return bool(load().get("semantic_chunk"))


def retrieval_min_score():
    """向量检索最低相似度阈值（0~1，余弦相似度；0=不过滤）。

    低于该值的向量候选会被丢弃，用于避免知识库没有相关内容时
    拿低分片段硬答（bge-m3 标定建议 0.3~0.4，具体值用评估集标定）。
    env MKAI_RETRIEVAL_MIN_SCORE 优先，文件 retrieval_min_score 其次，默认 0。
    """
    env = os.environ.get("MKAI_RETRIEVAL_MIN_SCORE", "").strip()
    try:
        if env:
            return float(env)
        return float(load().get("retrieval_min_score", 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def rate_limit():
    env = os.environ.get("MKAI_RATE_LIMIT", "").strip()
    try:
        if env:
            return int(env)
        return int(load().get("rate_limit", 120))
    except (TypeError, ValueError):
        return 120


def rate_window():
    env = os.environ.get("MKAI_RATE_WINDOW", "").strip()
    try:
        if env:
            return float(env)
        return float(load().get("rate_window", 60))
    except (TypeError, ValueError):
        return 60.0


DEFAULT_APPROVAL_TOOLS = "mcp__*"


def agent_approval_tools():
    """需要用户确认才能执行的 Agent 工具模式列表（支持 * 通配，默认 MCP 工具需确认）。

    环境变量 MKAI_AGENT_APPROVAL_TOOLS 优先（空字符串表示不确认任何工具）。
    """
    env = os.environ.get("MKAI_AGENT_APPROVAL_TOOLS")
    if env is not None:
        raw = env
    else:
        raw = load().get("agent_approval_tools", DEFAULT_APPROVAL_TOOLS)
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [p.strip() for p in str(raw or "").split(",") if p.strip()]


def snapshot():
    """设置页 GET /settings 里 retrieval/system 的数据源。"""
    return {
        "rerank": use_rerank(),
        "semantic_chunk": semantic_chunk(),
        "retrieval_min_score": retrieval_min_score(),
        "rate_limit": rate_limit(),
        "rate_window": rate_window(),
        "agent_approval_tools": ",".join(agent_approval_tools()),
    }
