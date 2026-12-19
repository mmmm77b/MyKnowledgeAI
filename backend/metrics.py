"""轻量 Prometheus 指标（不引依赖，手写文本格式）。

- 进程内计数器：请求数（按 path + status）、耗时总和、启动时间
- GET /metrics 输出 Prometheus exposition 文本（text/plain; version=0.0.4）

多 worker 时各进程各算各的（跟限流一样是进程内）—— 够单机/小部署用；
以后上真 Prometheus 客户端库时换掉这个小模块即可。
"""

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
    return "\n".join(lines) + "\n"
