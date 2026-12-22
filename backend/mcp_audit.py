"""MCP Server 调用审计：记录外部 AI 客户端对工具/资源/提示词的调用。

写日志失败只打 warning，绝不影响 MCP 调用本身（日志是旁路能力）。
"""

import json
import time

from backend.database import get_connection
from backend.logging_utils import get_logger

log = get_logger("mcp_audit")

MAX_ARGS_LEN = 500


def _summarize_args(args):
    if args is None:
        return ""
    try:
        text = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        text = str(args)
    return text[:MAX_ARGS_LEN]


def record_call(kind, name, args=None, ok=True, elapsed_ms=None, error=""):
    """写入一条 MCP 调用日志；任何异常都吞掉（不能影响 MCP 工具本身）。"""
    try:
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO mcp_call_logs (kind, name, args, ok, elapsed_ms, error) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (kind, name, _summarize_args(args), 1 if ok else 0,
                 int(elapsed_ms) if elapsed_ms is not None else None,
                 str(error or "")[:300]),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        log.warning("MCP 调用日志写入失败（忽略）：%s", exc)


def audited(kind, name, fn, **kwargs):
    """执行 fn(**kwargs) 并记录耗时/成功失败；异常原样抛出。"""
    started = time.perf_counter()
    try:
        result = fn(**kwargs)
    except Exception as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        record_call(kind, name, kwargs, False, elapsed, f"{type(exc).__name__}: {exc}")
        raise
    elapsed = int((time.perf_counter() - started) * 1000)
    record_call(kind, name, kwargs, True, elapsed, "")
    return result


def list_calls(limit=50, kind=None):
    """最近的调用日志（新的在前）。"""
    conn = get_connection()
    try:
        sql = "SELECT id, kind, name, args, ok, elapsed_ms, error, created_at FROM mcp_call_logs"
        args = []
        if kind:
            sql += " WHERE kind = ?"
            args.append(kind)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        item = dict(row)
        item["ok"] = bool(item.get("ok"))
        out.append(item)
    return out


def stats():
    """调用统计：总数、成功率、按 (kind, name) 聚合。"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT kind, name, ok, elapsed_ms FROM mcp_call_logs"
        ).fetchall()
    finally:
        conn.close()
    total = len(rows)
    ok_count = sum(1 for row in rows if row["ok"])
    grouped = {}
    for row in rows:
        key = (row["kind"], row["name"])
        item = grouped.setdefault(
            key, {"kind": row["kind"], "name": row["name"], "calls": 0, "ok": 0, "elapsed": []}
        )
        item["calls"] += 1
        if row["ok"]:
            item["ok"] += 1
        if row["elapsed_ms"] is not None:
            item["elapsed"].append(row["elapsed_ms"])
    by_name = []
    for item in sorted(grouped.values(), key=lambda x: x["calls"], reverse=True):
        elapsed = item.pop("elapsed")
        item["success_rate"] = round(item["ok"] / item["calls"], 4) if item["calls"] else 0.0
        item["avg_elapsed_ms"] = round(sum(elapsed) / len(elapsed)) if elapsed else None
        by_name.append(item)
    return {
        "total": total,
        "ok": ok_count,
        "failed": total - ok_count,
        "success_rate": round(ok_count / total, 4) if total else 0.0,
        "by_name": by_name,
    }
