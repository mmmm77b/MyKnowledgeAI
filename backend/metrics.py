"""轻量 Prometheus 指标（不引依赖，手写文本格式）。

- 进程内计数器：请求数（按 path + status）、耗时总和、启动时间
- GET /metrics 输出 Prometheus exposition 文本（text/plain; version=0.0.4）

多 worker 时各进程各算各的（跟限流一样是进程内）—— 够单机/小部署用；
以后上真 Prometheus 客户端库时换掉这个小模块即可。
"""

import json
import threading
import time

_started_at = time.time()
_lock = threading.Lock()
_requests = {}     # (path, status) -> count
_durations = {}    # path -> total seconds
_inflight = 0

# ---- 检索埋点 ----
_retrieval_calls = 0
_retrieval_seconds = 0.0
_retrieval_hits_sum = 0        # 每次返回的 top_k 数量之和
_rerank_calls = 0
_rerank_changed_top1 = 0       # rerank 后 top1 是否变了
_retrieval_last = {}           # 最近一次：query / 各后端候选数 / top 分数


def record_retrieval(seconds, returned=0, rerank_used=False, rerank_changed=False,
                     detail=None):
    """记一次 hybrid_search 调用。detail 是 dict（候选数、分数分布等，供 /metrics 展示）。"""
    global _retrieval_calls, _retrieval_seconds, _retrieval_hits_sum
    global _rerank_calls, _rerank_changed_top1, _retrieval_last
    with _lock:
        _retrieval_calls += 1
        _retrieval_seconds += seconds
        _retrieval_hits_sum += returned
        if rerank_used:
            _rerank_calls += 1
            if rerank_changed:
                _rerank_changed_top1 += 1
        if detail:
            _retrieval_last.clear()
            _retrieval_last.update(detail)


def retrieval_stats():
    """当前检索埋点（给 /metrics/retrieval 之类用）。"""
    with _lock:
        avg = (_retrieval_seconds / _retrieval_calls) if _retrieval_calls else 0.0
        return {
            "calls": _retrieval_calls,
            "avg_seconds": round(avg, 4),
            "returned_avg": round(_retrieval_hits_sum / _retrieval_calls, 2) if _retrieval_calls else 0,
            "rerank_calls": _rerank_calls,
            "rerank_changed_top1": _rerank_changed_top1,
            "last": dict(_retrieval_last),
        }


def record(path, status, seconds):
    global _inflight
    with _lock:
        key = (path, str(status))
        _requests[key] = _requests.get(key, 0) + 1
        _durations[path] = _durations.get(path, 0.0) + seconds


def inc_inflight():
    global _inflight
    with _lock:
        _inflight += 1


def dec_inflight():
    global _inflight
    with _lock:
        _inflight = max(0, _inflight - 1)


def reset():
    """测试用：清空计数器。"""
    global _inflight
    global _retrieval_calls, _retrieval_seconds, _retrieval_hits_sum
    global _rerank_calls, _rerank_changed_top1
    with _lock:
        _requests.clear()
        _durations.clear()
        _inflight = 0
        _retrieval_calls = 0
        _retrieval_seconds = 0.0
        _retrieval_hits_sum = 0
        _rerank_calls = 0
        _rerank_changed_top1 = 0
        _retrieval_last.clear()


def _esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"')


# ---- 业务数据指标（只读计数，不调模型） ----
_BUSINESS_HELP = {
    "mkai_documents": "知识库文档数",
    "mkai_chunks": "知识片段数",
    "mkai_sessions": "问答会话数",
    "mkai_messages": "问答消息数",
    "mkai_agent_runs": "Agent 运行总数",
    "mkai_agent_runs_by_status": "Agent 运行按状态计数",
    "mkai_notifications": "站内通知总数",
    "mkai_notifications_unread": "未读通知数",
    "mkai_learning_attempts": "学习自测答题记录数",
    "mkai_learning_plans": "学习计划数",
    "mkai_automation_runs": "定时任务执行历史数",
    "mkai_mcp_calls": "MCP 调用日志数",
    "mkai_agent_approvals_pending": "待确认 Agent 审批数",
    "mkai_memories": "用户长期记忆数",
    "mkai_spaces": "知识空间数",
    "mkai_schema_version": "数据库 schema 版本",
}


def _count(conn, table, where="", args=()):
    try:
        sql = f"SELECT COUNT(*) FROM {table}"
        if where:
            sql += " WHERE " + where
        row = conn.execute(sql, args).fetchone()
        return int(row[0] or 0) if row else 0
    except Exception:
        return 0


def collect_business_metrics():
    """采集业务数据计数；返回有序 dict（测试可直接断言）。"""
    from backend.database import get_connection
    conn = get_connection()
    try:
        by_status = {}
        try:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM agent_runs GROUP BY status").fetchall()
            for row in rows:
                by_status[str(row["status"] or "unknown")] = int(row["c"])
        except Exception:
            by_status = {}
        try:
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            schema_version = int(row[0] or 0) if row else 0
        except Exception:
            schema_version = 0
        return {
            "mkai_documents": _count(conn, "documents"),
            "mkai_chunks": _count(conn, "chunks"),
            "mkai_sessions": _count(conn, "sessions"),
            "mkai_messages": _count(conn, "messages"),
            "mkai_agent_runs": sum(by_status.values()),
            "mkai_agent_runs_by_status": by_status,
            "mkai_notifications": _count(conn, "notifications"),
            "mkai_notifications_unread": _count(conn, "notifications", "read = 0"),
            "mkai_learning_attempts": _count(conn, "learning_attempts"),
            "mkai_learning_plans": _count(conn, "learning_plans"),
            "mkai_automation_runs": _count(conn, "automation_runs"),
            "mkai_mcp_calls": _count(conn, "mcp_call_logs"),
            "mkai_agent_approvals_pending": _count(
                conn, "agent_approvals", "status = 'pending'"),
            "mkai_memories": _count(conn, "memories"),
            "mkai_spaces": _count(conn, "spaces"),
            "mkai_schema_version": schema_version,
        }
    finally:
        conn.close()


def _parse_crawl_sources(raw):
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _length_bucket(length):
    if length < 500:
        return "lt500"
    if length < 2000:
        return "500_2000"
    if length < 10000:
        return "2000_10000"
    return "gte_10000"


def collect_ingest_quality():
    """收录质量与抓取健康（只读统计，不调模型）。

    - crawl：最近一次抓取（crawl_status.sources）成功/失败的源数量与结束时间
    - length_distribution：documents.content 字符长度分桶
      （lt500 / 500_2000 / 2000_10000 / gte_10000）与平均长度
    - duplicate_rate：热点条目因相似/重复指向同一文档的比例
      （已收录 items 中重复指向数 / 已收录条目数，0-1）
    - noise_rate：status='skipped'（内容判定为垃圾/噪音跳过）文档占全部文档比例（0-1）
    """
    from backend.database import get_connection
    conn = get_connection()
    try:
        buckets = {"lt500": 0, "500_2000": 0, "2000_10000": 0, "gte_10000": 0}
        documents_total = 0
        skipped_docs = 0
        total_chars = 0
        try:
            rows = conn.execute(
                "SELECT content, status FROM documents"
            ).fetchall()
        except Exception:
            rows = []
        for row in rows:
            content = row["content"] or ""
            length = len(content)
            total_chars += length
            buckets[_length_bucket(length)] += 1
            documents_total += 1
            if (row["status"] or "active") == "skipped":
                skipped_docs += 1
        average_length = (
            round(total_chars / documents_total, 1) if documents_total else 0.0
        )

        ingested_items = 0
        duplicate_items = 0
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS total, COUNT(DISTINCT document_id) AS docs "
                "FROM items WHERE document_id IS NOT NULL"
            ).fetchone()
            ingested_items = int(row["total"] or 0) if row else 0
            distinct_docs = int(row["docs"] or 0) if row else 0
            duplicate_items = max(0, ingested_items - distinct_docs)
        except Exception:
            ingested_items = 0
            duplicate_items = 0

        crawl_ok = 0
        crawl_failed = 0
        crawl_finished_at = None
        try:
            row = conn.execute(
                "SELECT sources, finished_at FROM crawl_status WHERE id = 1"
            ).fetchone()
            if row:
                crawl_finished_at = row["finished_at"]
                for entry in _parse_crawl_sources(row["sources"]):
                    if isinstance(entry, dict) and entry.get("ok"):
                        crawl_ok += 1
                    else:
                        crawl_failed += 1
        except Exception:
            pass

        return {
            "crawl": {
                "ok": crawl_ok,
                "failed": crawl_failed,
                "finished_at": crawl_finished_at,
            },
            "length_distribution": buckets,
            "average_length": average_length,
            "documents_total": documents_total,
            "ingested_items": ingested_items,
            "duplicate_items": duplicate_items,
            "duplicate_rate": (
                round(duplicate_items / ingested_items, 4) if ingested_items else 0.0
            ),
            "noise_documents": skipped_docs,
            "noise_rate": (
                round(skipped_docs / documents_total, 4) if documents_total else 0.0
            ),
        }
    finally:
        conn.close()


def _quality_lines():
    try:
        data = collect_ingest_quality()
    except Exception:
        return []
    crawl = data["crawl"]
    lines = [
        "# HELP mkai_crawl_last_sources_ok Sources succeeded in latest crawl",
        "# TYPE mkai_crawl_last_sources_ok gauge",
        f"mkai_crawl_last_sources_ok {crawl['ok']}",
        "# HELP mkai_crawl_last_sources_failed Sources failed in latest crawl",
        "# TYPE mkai_crawl_last_sources_failed gauge",
        f"mkai_crawl_last_sources_failed {crawl['failed']}",
        "# HELP mkai_documents_content_length Documents by content length bucket",
        "# TYPE mkai_documents_content_length gauge",
    ]
    for bucket in ("lt500", "500_2000", "2000_10000", "gte_10000"):
        lines.append(
            f'mkai_documents_content_length{{bucket="{bucket}"}} '
            f"{data['length_distribution'][bucket]}"
        )
    lines.extend([
        "# HELP mkai_documents_avg_length Average document content length in chars",
        "# TYPE mkai_documents_avg_length gauge",
        f"mkai_documents_avg_length {data['average_length']}",
        "# HELP mkai_duplicate_rate Duplicate ingest rate (0-1)",
        "# TYPE mkai_duplicate_rate gauge",
        f"mkai_duplicate_rate {data['duplicate_rate']}",
        "# HELP mkai_noise_rate Skipped/noise document rate (0-1)",
        "# TYPE mkai_noise_rate gauge",
        f"mkai_noise_rate {data['noise_rate']}",
    ])
    return lines


def _business_lines():
    lines = []
    try:
        data = collect_business_metrics()
    except Exception:
        return []
    for name, value in data.items():
        desc = _BUSINESS_HELP.get(name)
        if name == "mkai_agent_runs_by_status":
            lines.append(f"# HELP {name} {desc}")
            lines.append(f"# TYPE {name} gauge")
            for status in sorted(value):
                lines.append(f'{name}{{status="{_esc(status)}"}} {value[status]}')
            continue
        if desc:
            lines.append(f"# HELP {name} {desc}")
            lines.append(f"# TYPE {name} gauge")
        lines.append(f"{name} {value}")
    return lines


def render():
    """输出 Prometheus 文本格式。"""
    lines = [
        "# HELP mkai_uptime_seconds Process uptime in seconds",
        "# TYPE mkai_uptime_seconds gauge",
        f"mkai_uptime_seconds {time.time() - _started_at:.3f}",
        "# HELP mkai_requests_total Total HTTP requests",
        "# TYPE mkai_requests_total counter",
    ]
    with _lock:
        for (path, status), n in sorted(_requests.items()):
            lines.append(
                f'mkai_requests_total{{path="{_esc(path)}",status="{status}"}} {n}'
            )
        lines.append("# HELP mkai_request_duration_seconds_sum Total time spent handling requests, by path")
        lines.append("# TYPE mkai_request_duration_seconds_sum counter")
        for path, s in sorted(_durations.items()):
            lines.append(
                f'mkai_request_duration_seconds_sum{{path="{_esc(path)}"}} {s:.6f}'
            )
        lines.append("# HELP mkai_requests_inflight Requests currently in flight")
        lines.append("# TYPE mkai_requests_inflight gauge")
        lines.append(f"mkai_requests_inflight {_inflight}")
        lines.append("# HELP mkai_retrieval_calls_total Total hybrid_search calls")
        lines.append("# TYPE mkai_retrieval_calls_total counter")
        lines.append(f"mkai_retrieval_calls_total {_retrieval_calls}")
        lines.append("# HELP mkai_retrieval_seconds_sum Total time spent in hybrid_search")
        lines.append("# TYPE mkai_retrieval_seconds_sum counter")
        lines.append(f"mkai_retrieval_seconds_sum {_retrieval_seconds:.6f}")
        lines.append("# HELP mkai_rerank_calls_total Total rerank (LLM listwise) calls")
        lines.append("# TYPE mkai_rerank_calls_total counter")
        lines.append(f"mkai_rerank_calls_total {_rerank_calls}")
        lines.append("# HELP mkai_rerank_changed_top1_total Times rerank changed the top-1 result")
        lines.append("# TYPE mkai_rerank_changed_top1_total counter")
        lines.append(f"mkai_rerank_changed_top1_total {_rerank_changed_top1}")
    lines.extend(_business_lines())
    lines.extend(_quality_lines())
    return "\n".join(lines) + "\n"
