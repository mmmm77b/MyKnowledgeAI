"""内容理解 Agent 的后台分析管线：文档落库后异步做「笔记 + 主线判定」。

为什么异步：build_note 要调 LLM（一篇可能几十秒），judge 还要判断；
同步跑会让上传页面一直转圈。改成：文档先落库 + 切片入库（立即可检索），
分析放后台线程，前端轮询 /documents/{id}/enrich 看结果。

状态（documents.enrich 列）：pending / running / done / error
老文档该列为 NULL → 视为 done（早就有笔记了）。

覆盖三条入口：上传、热点收录、视频收录。
"""

import json
import threading

from backend.database import get_connection


def get_mainline(user_id):
    """当前用户的主线（users.mainline）；没设置返回 ""。"""
    conn = get_connection()
    try:
        row = conn.execute("SELECT mainline FROM users WHERE id = ?",
                           (user_id,)).fetchone()
        return (row["mainline"] or "") if row else ""
    except Exception:
        return ""
    finally:
        conn.close()


def set_enrich(document_id, state, error=""):
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE documents SET enrich = ?, enrich_error = ? WHERE id = ?",
            (state, error or "", document_id),
        )
        conn.commit()
    finally:
        conn.close()


def analyze_document(document_id, title, content, user_id):
    """后台线程里跑：生成笔记 → 对照主线判定 → 更新文档。失败记 error。

    只在 enrich 还是 pending 时认领任务；用户已手动改过状态（enrich=done）→ 不覆盖。
    """
    from backend.summarize import build_note
    from backend import content_judge

    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE documents SET enrich = 'running' WHERE id = ? AND enrich = 'pending'",
            (document_id,),
        )
        conn.commit()
        if cur.rowcount == 0:
            return   # 已被用户手动决定 / 已被别的线程认领
    finally:
        conn.close()

    try:
        note = build_note(title, content) or {}
        mainline = get_mainline(user_id)
        verdict = content_judge.judge(title, note, mainline=mainline)
        v = verdict.get("verdict", "pending")

        if v == "skip":
            status = "skipped"
        elif v == "match":
            status = "active"
        else:
            status = "pending"

        conn = get_connection()
        try:
            # 只有还在 running 时才写回（用户中途手动改了状态 → 不覆盖）
            conn.execute(
                "UPDATE documents SET summary = ?, status = ?, recommend = ?, "
                "enrich = 'done', enrich_error = '' WHERE id = ? AND enrich = 'running'",
                (json.dumps(note, ensure_ascii=False), status,
                 verdict.get("recommend") or "", document_id),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        try:
            conn = get_connection()
            try:
                conn.execute(
                    "UPDATE documents SET enrich = 'error', enrich_error = ? "
                    "WHERE id = ? AND enrich = 'running'",
                    (f"{type(exc).__name__}: {exc}", document_id),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass


def start_analyze(document_id, title, content, user_id):
    """起一个后台线程做分析（立刻返回）。"""
    set_enrich(document_id, "pending")
    threading.Thread(
        target=analyze_document,
        args=(document_id, title, content, user_id),
        daemon=True,
    ).start()


def enrich_status(document_id):
    """给前端轮询用的状态。"""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT enrich, enrich_error FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return {"state": "unknown"}
    state = row["enrich"] or "done"
    return {"state": state, "error": row["enrich_error"] or ""}
