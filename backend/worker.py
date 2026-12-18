"""Redis 任务队列的 worker 进程。

用法（需要先设 MKAI_REDIS_URL）：
    python -m backend.worker
docker compose 里是单独的 worker 服务。
"""

from backend import task_queue


def main():
    if not task_queue.enabled():
        print("MKAI_REDIS_URL 未设置 —— 没启用 Redis 队列（单机模式用线程，不需要 worker）")
        return 1
    task_queue.run_worker()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
