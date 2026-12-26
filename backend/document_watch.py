"""文档更新监视（document watch）：URL 文档 / GitHub 项目更新 → 新增一版知识库文档。

设计参考 AnythingLLM 的 watched-document sync（server/jobs/sync-watched-documents.js）：
- document_watch 存 watch 状态（content_hash / next_sync_at / fail_count）
- document_sync_run 存每次同步记录（success / unchanged / failed / stopped）
- 内容没变：只推进 next_sync_at（不重新 embedding）
- 内容变了：新增一篇文档（不覆盖原文档）→ 切片向量 → 后台笔记
- 连续失败 5 次：enabled=0 自动停止
"""

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from backend.database import get_connection

DEFAULT_INTERVAL_MINUTES = 30
MIN_INTERVAL_MINUTES = 5
MAX_INTERVAL_MINUTES = 24 * 60
MAX_FAILURES = 5
MAX_RELEASES_PER_SYNC = 5

_watch_worker = None
_watch_lock = threading.Lock()


def _now_dt():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt):
    return dt.replace(microsecond=0).isoformat()


def _after(dt, minutes):
    return _iso(dt + timedelta(minutes=int(minutes)))


def _content_hash(text):
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()


def _normalize_interval(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError("interval_minutes 必须是整数")
    if n < MIN_INTERVAL_MINUTES or n > MAX_INTERVAL_MINUTES:
        raise ValueError(f"interval_minutes 必须在 {MIN_INTERVAL_MINUTES} 到 {MAX_INTERVAL_MINUTES} 之间")
    return n


def _normalize_space_id(conn, user_id, space_id):
    try:
        sid = int(space_id or 0)
    except (TypeError, ValueError):
        raise ValueError("space_id 必须是整数")
    if sid < 0:
        raise ValueError("space_id 不能为负")
    if sid > 0:
        row = conn.execute(
            "SELECT id FROM spaces WHERE id = ? AND user_id = ?", (sid, int(user_id or 0))
        ).fetchone()
        if not row:
            raise ValueError("知识空间不存在")
    return sid


def normalize_url(value):
    raw = (value or "").strip()
    if not raw:
        raise ValueError("数据源 URL 不能为空")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("数据源 URL 必须是 http(s) 地址")
    return raw


def normalize_github_repo(value):
    """把 owner/repo 或 GitHub URL 规范成 owner/repo。"""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("GitHub 项目不能为空")
    raw = raw.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    if "github.com" in raw.lower():
        parsed = urlparse(raw if "://" in raw else "https://" + raw)
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) < 2:
            raise ValueError("GitHub 项目地址格式应为 https://github.com/owner/repo")
        owner, repo = parts[0], parts[1]
    else:
        parts = [p for p in raw.split("/") if p]
        if len(parts) != 2:
            raise ValueError("GitHub 项目格式应为 owner/repo")
        owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]
    pat = re.compile(r"^[A-Za-z0-9_.-]+$")
    if not pat.match(owner) or not pat.match(repo):
        raise ValueError("GitHub 项目格式应为 owner/repo")
    return f"{owner}/{repo}"


def _watch_row(conn, watch_id):
    return conn.execute("SELECT * FROM document_watch WHERE id = ?", (watch_id,)).fetchone()


def _public_watch(conn, row):
    data = dict(row)
    data["enabled"] = bool(data.get("enabled"))
    last = conn.execute(
        "SELECT id, status, document_id, message, created_at FROM document_sync_run "
        "WHERE watch_id = ? ORDER BY id DESC LIMIT 1",
        (row["id"],),
    ).fetchone()
    data["last_run"] = dict(last) if last else None
    return data


def list_watches(user_id=None, source_type=None):
    conn = get_connection()
    try:
        sql = "SELECT * FROM document_watch WHERE 1=1"
        args = []
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(int(user_id))
        if source_type:
            sql += " AND source_type = ?"
            args.append(source_type)
        sql += " ORDER BY id DESC"
        return [_public_watch(conn, r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def get_watch(watch_id, user_id=None):
    conn = get_connection()
    try:
        row = _watch_row(conn, watch_id)
        if not row or (user_id is not None and int(row["user_id"] or 0) != int(user_id or 0)):
            return None
        return _public_watch(conn, row)
    finally:
        conn.close()


def list_sync_runs(watch_id, user_id, limit=20):
    conn = get_connection()
    try:
        row = _watch_row(conn, watch_id)
        if not row or int(row["user_id"] or 0) != int(user_id or 0):
            return None
        rows = conn.execute(
            "SELECT id, status, document_id, message, created_at FROM document_sync_run "
            "WHERE watch_id = ? ORDER BY id DESC LIMIT ?",
            (watch_id, max(1, min(int(limit or 20), 100))),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_watch_for_document(document_id, user_id):
    conn = get_connection()
    try:
        doc = conn.execute(
            "SELECT id, user_id, source_url FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if not doc or int(doc["user_id"] or 0) != int(user_id or 0):
            return None
        url = (doc["source_url"] or "").strip()
        if not url:
            return None
        row = conn.execute(
            "SELECT * FROM document_watch WHERE user_id = ? AND source_type = 'url' AND source_ref = ?",
            (int(user_id or 0), url),
        ).fetchone()
        return _public_watch(conn, row) if row else None
    finally:
        conn.close()


def start_document_watch(document_id, user_id, interval_minutes=DEFAULT_INTERVAL_MINUTES):
    interval = _normalize_interval(interval_minutes)
    now = _now_dt()
    conn = get_connection()
    try:
        doc = conn.execute(
            "SELECT id, user_id, title, filename, content, source_url, space_id FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
        if not doc or int(doc["user_id"] or 0) != int(user_id or 0):
            raise LookupError("文档不存在")
        url = (doc["source_url"] or "").strip()
        if not url:
            raise ValueError("该文档没有原始链接，无法监视更新")
        row = conn.execute(
            "SELECT * FROM document_watch WHERE user_id = ? AND source_type = 'url' AND source_ref = ?",
            (int(user_id or 0), url),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE document_watch SET enabled = 1, fail_count = 0, last_error = NULL, "
                "interval_minutes = ?, space_id = ?, next_sync_at = COALESCE(next_sync_at, ?), updated_at = ? "
                "WHERE id = ?",
                (interval, int(doc["space_id"] or 0), _iso(now), _iso(now), row["id"]),
            )
            watch_id = row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO document_watch "
                "(user_id, source_type, source_ref, document_id, title, content_hash, enabled, "
                "interval_minutes, space_id, next_sync_at, created_at, updated_at) "
                "VALUES (?, 'url', ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
                (int(user_id or 0), url, document_id, doc["title"] or doc["filename"],
                 _content_hash(doc["content"] or ""), interval, int(doc["space_id"] or 0),
                 _iso(now), _iso(now), _iso(now)),
            )
            watch_id = cur.lastrowid
        conn.commit()
        return _public_watch(conn, _watch_row(conn, watch_id))
    finally:
        conn.close()


def start_github_watch(repo, user_id, interval_minutes=DEFAULT_INTERVAL_MINUTES, space_id=0):
    canonical = normalize_github_repo(repo)
    interval = _normalize_interval(interval_minutes)
    now = _iso(_now_dt())
    conn = get_connection()
    try:
        sid = _normalize_space_id(conn, user_id, space_id)
        row = conn.execute(
            "SELECT * FROM document_watch WHERE user_id = ? AND source_type = 'github_repo' AND source_ref = ?",
            (int(user_id or 0), canonical),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE document_watch SET enabled = 1, fail_count = 0, last_error = NULL, "
                "interval_minutes = ?, space_id = ?, next_sync_at = COALESCE(next_sync_at, ?), updated_at = ? "
                "WHERE id = ?",
                (interval, sid, now, now, row["id"]),
            )
            watch_id = row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO document_watch "
                "(user_id, source_type, source_ref, document_id, title, content_hash, enabled, "
                "interval_minutes, space_id, next_sync_at, created_at, updated_at) "
                "VALUES (?, 'github_repo', ?, NULL, ?, NULL, 1, ?, ?, ?, ?, ?)",
                (int(user_id or 0), canonical, canonical, interval, sid, now, now, now),
            )
            watch_id = cur.lastrowid
        conn.commit()
        return _public_watch(conn, _watch_row(conn, watch_id))
    finally:
        conn.close()


def start_url_watch(url, user_id, interval_minutes=DEFAULT_INTERVAL_MINUTES, space_id=0, title=""):
    """新增网页数据源：立即到期，首次 sync 抓正文建文档，后续变更新增版本。"""
    canonical = normalize_url(url)
    interval = _normalize_interval(interval_minutes)
    now = _iso(_now_dt())
    display = (title or "").strip() or (urlparse(canonical).netloc or canonical)
    conn = get_connection()
    try:
        sid = _normalize_space_id(conn, user_id, space_id)
        row = conn.execute(
            "SELECT * FROM document_watch WHERE user_id = ? AND source_type = 'url' AND source_ref = ?",
            (int(user_id or 0), canonical),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE document_watch SET enabled = 1, fail_count = 0, last_error = NULL, "
                "interval_minutes = ?, space_id = ?, title = COALESCE(NULLIF(?, ''), title), "
                "next_sync_at = COALESCE(next_sync_at, ?), updated_at = ? WHERE id = ?",
                (interval, sid, display, now, now, row["id"]),
            )
            watch_id = row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO document_watch "
                "(user_id, source_type, source_ref, document_id, title, content_hash, enabled, "
                "interval_minutes, space_id, next_sync_at, created_at, updated_at) "
                "VALUES (?, 'url', ?, NULL, ?, NULL, 1, ?, ?, ?, ?, ?)",
                (int(user_id or 0), canonical, display, interval, sid, now, now, now),
            )
            watch_id = cur.lastrowid
        conn.commit()
        return _public_watch(conn, _watch_row(conn, watch_id))
    finally:
        conn.close()


def stop_watch(watch_id, user_id):
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE document_watch SET enabled = 0, next_sync_at = NULL, updated_at = ? "
            "WHERE id = ? AND user_id = ?",
            (_iso(_now_dt()), watch_id, int(user_id or 0)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _fetch_url_content(url):
    from backend import extract as extract_mod
    text, backend = extract_mod.extract_article(url)
    return (text or "").strip(), backend


def _fetch_github_releases(repo, per_page=30, timeout=15):
    import requests
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "mkai-document-watch",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = (os.environ.get("MKAI_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = "Bearer " + token
    r = requests.get(
        f"https://api.github.com/repos/{repo}/releases?per_page={per_page}",
        headers=headers, timeout=timeout,
    )
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        raise ValueError("GitHub releases 返回格式异常")
    return data


def _create_version_document(watch, title, filename, content, source_url, parse_meta=None):
    """新增一版本文档（不覆盖原文档）+ 切片向量 + 后台笔记。"""
    from backend import chunk_service
    from backend import ingest_pipeline

    uid = int(watch["user_id"] or 0)
    md5 = hashlib.md5(content.encode("utf-8")).hexdigest()
    conn = get_connection()
    try:
        dup = conn.execute(
            "SELECT id FROM documents WHERE user_id = ? AND md5 = ? LIMIT 1",
            (uid, md5),
        ).fetchone()
        if dup:
            return dup["id"], False
        orig = conn.execute(
            "SELECT space_id FROM documents WHERE id = ?", (watch.get("document_id") or 0,)
        ).fetchone()
        space_id = int(watch.get("space_id") or (orig["space_id"] if orig else 0) or 0)
        cur = conn.execute(
            "INSERT INTO documents "
            "(filename, content, source_url, user_id, title, status, md5, enrich, space_id, parse_meta) "
            "VALUES (?, ?, ?, ?, ?, 'pending', ?, 'pending', ?, ?)",
            (filename[:200], content, source_url, uid, title[:200], md5, space_id,
             json.dumps(parse_meta or {}, ensure_ascii=False)),
        )
        doc_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    chunk_service.save_document_chunks(doc_id, content)
    try:
        ingest_pipeline.start_analyze(doc_id, title, content, uid)
    except Exception:
        pass
    return doc_id, True


def _release_title(repo, rel):
    tag = (rel.get("tag_name") or "").strip() or "release"
    name = (rel.get("name") or "").strip()
    title = f"{repo} {name or tag} 版本更新"
    if rel.get("prerelease"):
        title += "（预发布）"
    return title, tag


def _sync_url(watch, now):
    text, _backend = _fetch_url_content(watch["source_ref"])
    text = (text or "").strip()
    if not text:
        raise ValueError("没有抓到正文内容")
    new_hash = _content_hash(text)
    if new_hash == watch["content_hash"]:
        return {"status": "unchanged", "message": "内容未变", "content_hash": new_hash}

    conn = get_connection()
    try:
        latest_doc = conn.execute(
            "SELECT id, title, filename FROM documents WHERE id = ?", (watch["document_id"] or 0,)
        ).fetchone()
    finally:
        conn.close()
    base_title = (latest_doc["title"] if latest_doc and latest_doc["title"] else watch.get("title") or watch["source_ref"])
    base_filename = (
        latest_doc["filename"] if latest_doc
        else ((urlparse(watch["source_ref"]).netloc or "document").replace(":", "_") + ".md")
    ) or "document.md"
    if watch.get("document_id"):
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        title = f"{base_title}（更新 {stamp}）"
        filename = f"{base_filename} · 更新 {stamp}"
    else:
        title = base_title
        filename = base_filename
    new_id, created = _create_version_document(
        watch, title, filename, text, watch["source_ref"],
        parse_meta={"watch": True, "source_type": "url", "from_document": watch["document_id"]},
    )
    if not created:
        return {"status": "unchanged", "message": "内容已在知识库（md5 相同）", "content_hash": new_hash}
    return {"status": "success", "document_id": new_id, "message": f"已新增文档 #{new_id}",
            "content_hash": new_hash}


def _sync_github(watch, now):
    repo = watch["source_ref"]
    releases = _fetch_github_releases(repo)
    releases = [r for r in releases if isinstance(r, dict) and not r.get("draft")]
    if not releases:
        return {"status": "unchanged", "message": "没有 release"}
    latest_key = str(releases[0].get("id") or releases[0].get("tag_name") or "")
    if watch["content_hash"] and latest_key == watch["content_hash"]:
        return {"status": "unchanged", "message": "无新 release", "content_hash": latest_key}

    conn = get_connection()
    try:
        seen = {
            r[0] for r in conn.execute(
                "SELECT source_url FROM documents WHERE user_id = ? AND source_url IS NOT NULL",
                (int(watch["user_id"] or 0),),
            ).fetchall()
        }
    finally:
        conn.close()
    new = [r for r in releases if r.get("html_url") and r["html_url"] not in seen]
    limit = 1 if not watch["content_hash"] else MAX_RELEASES_PER_SYNC
    new = new[:limit]
    if not new:
        return {"status": "unchanged", "message": "无新 release（已在知识库）", "content_hash": latest_key}

    last_id = None
    for rel in new:
        title, tag = _release_title(repo, rel)
        body = (rel.get("body") or "").strip() or "（该 release 没有填写说明）"
        content = (
            f"# {title}\n\n"
            f"- 仓库：{repo}\n- 版本：{tag}\n"
            f"- 发布时间：{rel.get('published_at') or rel.get('created_at') or ''}\n"
            f"- 原文链接：{rel.get('html_url') or ''}\n\n{body}\n"
        )
        safe_tag = re.sub(r"[^A-Za-z0-9_.-]+", "_", tag)[:60] or "release"
        filename = f"github-{repo.replace('/', '-')}-{safe_tag}.md"
        new_id, created = _create_version_document(
            watch, title, filename, content, rel.get("html_url") or "",
            parse_meta={"watch": True, "source_type": "github_repo", "repo": repo,
                        "tag": tag, "release_id": rel.get("id")},
        )
        if created:
            last_id = new_id
    return {"status": "success", "document_id": last_id,
            "message": f"新增 {len(new)} 篇 release 更新", "content_hash": latest_key}


def sync_watch(watch_id, now=None):
    """处理一个 watch：成功/不变/失败；自动推进 next_sync_at 与 fail_count。"""
    now_dt = now or _now_dt()
    now_iso = _iso(now_dt)
    conn = get_connection()
    try:
        row = _watch_row(conn, watch_id)
        if not row:
            return {"watch_id": watch_id, "status": "missing"}
        if not row["enabled"]:
            return {"watch_id": watch_id, "status": "disabled"}
        watch = dict(row)
        interval = int(watch.get("interval_minutes") or DEFAULT_INTERVAL_MINUTES)
        try:
            if watch["source_type"] == "github_repo":
                outcome = _sync_github(watch, now_dt)
            else:
                outcome = _sync_url(watch, now_dt)
        except Exception as exc:
            outcome = {"status": "failed", "message": f"{type(exc).__name__}: {exc}"}

        if outcome.get("status") == "failed":
            fail_count = int(watch.get("fail_count") or 0) + 1
            message = outcome.get("message") or "同步失败"
            if fail_count >= MAX_FAILURES:
                conn.execute(
                    "UPDATE document_watch SET fail_count = ?, enabled = 0, next_sync_at = NULL, "
                    "last_error = ?, updated_at = ? WHERE id = ?",
                    (fail_count, message[:500], now_iso, watch_id),
                )
                status = "stopped"
                message = f"连续失败 {fail_count} 次，已自动停止：{message}"
            else:
                conn.execute(
                    "UPDATE document_watch SET fail_count = ?, next_sync_at = ?, "
                    "last_error = ?, updated_at = ? WHERE id = ?",
                    (fail_count, _after(now_dt, interval), message[:500], now_iso, watch_id),
                )
                status = "failed"
            conn.execute(
                "INSERT INTO document_sync_run (watch_id, status, message, created_at) VALUES (?, ?, ?, ?)",
                (watch_id, status, message[:500], now_iso),
            )
            conn.commit()
            return {"watch_id": watch_id, "status": status, "fail_count": fail_count, "message": message}

        status = outcome.get("status") or "unchanged"
        new_document_id = outcome.get("document_id")
        new_hash = outcome.get("content_hash")
        conn.execute(
            "UPDATE document_watch SET fail_count = 0, last_synced_at = ?, next_sync_at = ?, "
            "last_error = NULL, updated_at = ?, "
            "content_hash = COALESCE(?, content_hash), document_id = COALESCE(?, document_id) "
            "WHERE id = ?",
            (now_iso, _after(now_dt, interval), now_iso, new_hash, new_document_id, watch_id),
        )
        conn.execute(
            "INSERT INTO document_sync_run (watch_id, status, document_id, message, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (watch_id, status, new_document_id, (outcome.get("message") or "")[:500], now_iso),
        )
        conn.commit()
        return {"watch_id": watch_id, "status": status, "document_id": new_document_id,
                "message": outcome.get("message") or ""}
    finally:
        conn.close()


def due_watches(now_iso=None):
    now_iso = now_iso or _iso(_now_dt())
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM document_watch WHERE enabled = 1 AND "
            "(next_sync_at IS NULL OR next_sync_at <= ?) ORDER BY id", (now_iso,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def process_due(now_iso=None):
    results = []
    for w in due_watches(now_iso):
        try:
            results.append(sync_watch(w["id"]))
        except Exception as exc:
            results.append({"watch_id": w["id"], "status": "failed", "message": str(exc)})
    return results


def _worker_run():
    global _watch_worker
    try:
        process_due()
    finally:
        with _watch_lock:
            _watch_worker = None


def kick():
    """scheduler 每 20s 调：有到期 watch 就派后台线程处理，不阻塞。"""
    global _watch_worker
    with _watch_lock:
        if _watch_worker is not None and _watch_worker.is_alive():
            return False
    if not due_watches():
        return False
    with _watch_lock:
        if _watch_worker is not None and _watch_worker.is_alive():
            return False
        _watch_worker = threading.Thread(target=_worker_run, daemon=True, name="document-watch")
        _watch_worker.start()
    return True
