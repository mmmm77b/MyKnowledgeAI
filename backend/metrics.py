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
    with _lock:
        _requests.clear()
        _durations.clear()
        _inflight = 0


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
    return "\n".join(lines) + "\n"
