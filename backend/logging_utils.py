"""结构化日志：统一的 logger，预留调试与可观测空间。

设计：
- 全局只有一个 logger，按模块名取子 logger，日志里带模块名，方便定位。
- 通过环境变量 MKAI_LOG_LEVEL 控制级别（DEBUG/INFO/WARNING/ERROR）。
- 预留一个可替换的 sink 接口（get_logger 集中创建），
  以后要接文件、OpenTelemetry、结构化 JSON 只改这一处。

用法：
    from backend.logging_utils import get_logger
    log = get_logger(__name__)
    log.info("收录开始 item_id=%s", item_id)
"""

import logging
import os

# 环境变量控制级别，默认 INFO；调试时设 MKAI_LOG_LEVEL=DEBUG
_LEVEL = os.environ.get("MKAI_LOG_LEVEL", "INFO").upper()
_LEVEL = getattr(logging, _LEVEL, logging.INFO)

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def _build_logger(name):
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMAT))
        logger.addHandler(handler)
        logger.setLevel(_LEVEL)
        # 不让日志向上冒泡重复打印
        logger.propagate = False
    return logger


def get_logger(name="MyKnowledgeAI"):
    """取一个 logger。集中创建点，方便以后替换 sink。"""
    return _build_logger(name)


def set_level(level):
    """运行时动态调级别（调试用）。"""
    global _LEVEL
    _LEVEL = getattr(logging, level.upper(), logging.INFO)
    logging.getLogger("MyKnowledgeAI").setLevel(_LEVEL)
