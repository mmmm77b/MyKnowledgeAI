"""AI 技术热点：抓取编排、去重、打分、聚类、入库。

设计要点：
- 源配置在 data/sources.json，加源不改代码
- 一个源配多个后端，前一个挂了自动换下一个
- 同一事件被多个源报道 -> 多源佐证 -> 分数更高
"""

import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from backend import adapters, feeds
from backend import retry_runner
from backend import extract as extract_text
from backend import sources_config
from backend.database import get_connection

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = sources_config.CONFIG_PATH

# URL 里这些参数是跟踪用的，去掉后同一篇文章才算同一条
_TRACKING_PREFIXES = ("utm_", "spm", "fbclid", "gclid", "yclid", "mc_cid", "ref_src")
_TRACKING_KEYS = {"ref", "referrer", "source", "from", "share", "share_token", "scene", "sr_share"}

_status_lock = threading.Lock()


def _empty_crawl_status():
    """抓取状态的默认结构（字段名与历史接口返回保持一致）。"""
    return {
        "running": False,
        "started_at": None,
        "finished_at": None,
        "added": 0,
        "sources": [],
        "error": "",
    }


def _read_crawl_status():
    """从 crawl_status 单行表读抓取状态（多 worker / 多进程共享同一份）。"""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT running, started_at, finished_at, added, sources, error "
            "FROM crawl_status WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return _empty_crawl_status()
    try:
        sources = json.loads(row["sources"] or "[]")
    except (TypeError, ValueError):
        sources = []
    if not isinstance(sources, list):
        sources = []
    return {
        "running": bool(row["running"]),
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "added": int(row["added"] or 0),
        "sources": sources,
        "error": row["error"] or "",
    }


def _write_crawl_status(status):
    """把抓取状态写回 crawl_status 表（id=1，UPSERT）。"""
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO crawl_status "
            "(id, running, started_at, finished_at, added, sources, error) "
            "VALUES (1, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "running = excluded.running, started_at = excluded.started_at, "
            "finished_at = excluded.finished_at, added = excluded.added, "
            "sources = excluded.sources, error = excluded.error",
            (
                1 if status.get("running") else 0,
                status.get("started_at"),
                status.get("finished_at"),
                int(status.get("added") or 0),
                json.dumps(status.get("sources") or [], ensure_ascii=False),
                status.get("error") or "",
            ),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- 基础工具

def now_iso():
    return datetime.now(timezone.utc).isoformat()


def load_config():
    """每次现读，前端改完配置下一次抓取立刻生效。"""
    return sources_config.load()


def normalize_url(url):
    """去掉 fragment 和跟踪参数，主机名统一小写。"""
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith(_TRACKING_PREFIXES)
        and key.lower() not in _TRACKING_KEYS
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), path, "", urlencode(query), "")
    )


def url_hash(url):
    return hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()


def norm_title(title):
    return re.sub(r"[\W_]+", "", (title or "").lower())


def simhash(text, bits=64):
    """标题指纹：中文按 2 字滑窗，英文按词。"""
    tokens = [t for t in re.split(r"[^\w\u4e00-\u9fff]+", (text or "").lower()) if t]
    grams = []
    for token in tokens:
        if re.match(r"[\u4e00-\u9fff]", token):
            grams.extend(token[i:i + 2] for i in range(max(1, len(token) - 1)))
        else:
            grams.append(token)
    if not grams:
        return 0
    vector = [0] * bits
    for gram in grams:
        digest = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16)
        for index in range(bits):
            vector[index] += 1 if (digest >> index) & 1 else -1
    value = 0
    for index, weight in enumerate(vector):
        if weight > 0:
            value |= 1 << index
    return value


def hamming(left, right):
    return bin(int(left) ^ int(right)).count("1")


# ---------------------------------------------------------------- 抓取

def crawl_source(source, settings):
    """按 priority 依次尝试后端，返回 (items, 用了哪个后端, 耗时ms, 错误)。"""
    errors = []
    backends = sorted(
        source.get("backends", []), key=lambda item: item.get("priority", 99)
    )
    for backend in backends:
        impl = backend.get("impl")
        func = adapters.BACKENDS.get(impl)
        if func is None:
            errors.append(f"{impl}: 未实现的适配器")
            continue
        started = time.time()
        try:
            items = retry_runner.run_with_retry(lambda f=func, b=backend: f(b, settings))
            latency = int((time.time() - started) * 1000)
            return items, impl, latency, ""
        except Exception as exc:
            errors.append(f"{impl}: {type(exc).__name__}: {exc}")
    return [], None, 0, " | ".join(errors) or "没有可用的后端"


def record_health(source_id, name, weight, backend, ok, latency, error=""):
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO sources
                (source_id, name, weight, backend, ok, latency_ms, last_run_at, last_error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                name = excluded.name,
                weight = excluded.weight,
                backend = excluded.backend,
                ok = excluded.ok,
                latency_ms = excluded.latency_ms,
                last_run_at = excluded.last_run_at,
                last_error = excluded.last_error
            """,
            (
                source_id,
                name,
                weight,
                backend,
                1 if ok else 0,
                latency,
                now_iso(),
                error,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def save_items(source, items):
    """入库，靠 (source_id, external_id) 唯一约束天然去重。"""
    conn = get_connection()
    added = 0
    new_ids = []
    try:
        for item in items:
            if not item.url or not item.title:
                continue
            published = item.published_at or datetime.now(timezone.utc)
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO items
                    (source_id, external_id, title, url, url_hash,
                     title_simhash, summary, published_at, engagement)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source["id"],
                    item.external_id,
                    item.title.strip(),
                    item.url,
                    url_hash(item.url),
                    str(simhash(item.title)),
                    item.summary or "",
                    published.astimezone(timezone.utc).isoformat(),
                    float(item.engagement or 0),
                ),
            )
            if cursor.rowcount > 0:
                added += 1
                new_ids.append(cursor.lastrowid)
        conn.commit()
    finally:
        conn.close()
    source["_last_added_ids"] = new_ids
    return added


# ---------------------------------------------------------------- 跨进程抓取锁

CRAWL_LOCK_TTL_SECONDS = 600   # 拿锁后 10 分钟有效期（防 worker 崩了锁不还）
CRAWL_MAX_WORKERS = 3          # 单次抓取的并发源数上限（默认 3，防止打满本机/被目标站限流）
MAX_CRAWL_WORKERS = 8          # 环境变量允许调高的硬上限


def crawl_max_workers():
    """抓取并发线程数：MKAI_CRAWL_WORKERS，默认 3，非法或 <1 回退 3，>8 截到 8。"""
    raw = (os.environ.get("MKAI_CRAWL_WORKERS") or "").strip()
    if not raw:
        return CRAWL_MAX_WORKERS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return CRAWL_MAX_WORKERS
    if value < 1:
        return CRAWL_MAX_WORKERS
    return min(value, MAX_CRAWL_WORKERS)


def auto_ingest_limit(source=None):
    """每轮每源自动收录最多几条（source.auto_ingest_limit > MKAI_AUTO_INGEST_LIMIT > 3）。"""
    raw = os.environ.get("MKAI_AUTO_INGEST_LIMIT", "3")
    if source and source.get("auto_ingest_limit") is not None:
        raw = source.get("auto_ingest_limit")
    try:
        return max(1, min(int(raw), 20))
    except (TypeError, ValueError):
        return 3


def _auto_ingest_new(source):
    ids = list(source.get("_last_added_ids") or [])
    count = 0
    for item_id in ids[:auto_ingest_limit(source)]:
        try:
            start_ingest(item_id, user_id=0)
            count += 1
        except Exception:
            continue
    return count


def _direct_ingest_new(source, space_id):
    """采集源直连知识库：本轮新增条目全部直接发起收录，归属 space_id。"""
    ids = list(source.get("_last_added_ids") or [])
    count = 0
    sid = int(space_id or 0)
    for item_id in ids:
        try:
            start_ingest(item_id, user_id=0, space_id=sid)
            count += 1
        except Exception:
            continue
    return count


def _try_acquire_crawl_lock(owner, ttl_seconds=CRAWL_LOCK_TTL_SECONDS):
    """用 crawl_lock 表做 CAS 抢锁：锁为空 / 已过期 才能抢到。"""

    now = now_iso()
    expires = (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).isoformat()
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE crawl_lock SET owner = ?, expires_at = ? "
            "WHERE id = 1 AND (owner IS NULL OR expires_at IS NULL OR expires_at < ?)",
            (owner, expires, now),
        )
        conn.commit()
        return cur.rowcount == 1
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False
    finally:
        conn.close()


def _release_crawl_lock(owner):
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE crawl_lock SET owner = NULL, expires_at = NULL "
            "WHERE id = 1 AND owner = ?",
            (owner,),
        )
        conn.commit()
    finally:
        conn.close()


def crawl_all(only=None):
    """抓所有启用的源。only 传 id 列表可以只抓指定的几个。

    抓取状态落在 crawl_status 表（多 worker 共享）；跨进程互斥仍用
    crawl_lock 表做 CAS 抢锁：抢不到说明别的进程在抓，直接返回 running，
    不覆盖对方写入的状态。源之间用 ThreadPoolExecutor 有限并发（默认 3），
    逐源结果按配置顺序落 status；单个源抛错只记在它自己头上，不影响其他源。
    """
    lock_owner = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    if not _try_acquire_crawl_lock(lock_owner):
        return {"status": "running"}

    started_dt = datetime.now(timezone.utc)
    try:
        docs_before = _document_count()
    except Exception:
        docs_before = 0
    status = _empty_crawl_status()
    status.update(running=True, started_at=now_iso())
    with _status_lock:
        _write_crawl_status(status)

    def run_one(index, source, settings, results):
        """抓一个源：抓取 → 入库 → 记健康 → 写进度；异常隔离在该源内。"""
        local_error = ""
        try:
            items, backend, latency, error = crawl_source(source, settings)
            ok = backend is not None
            added_here = save_items(source, items) if ok else 0
            auto_ingested = 0
            if ok and added_here:
                if source.get("kb_space_id") is not None:
                    try:
                        auto_ingested = _direct_ingest_new(source, source.get("kb_space_id"))
                    except (TypeError, ValueError):
                        auto_ingested = 0
                elif source.get("auto_ingest"):
                    auto_ingested = _auto_ingest_new(source)
            record_health(
                source["id"],
                source.get("name", source["id"]),
                float(source.get("weight", 1.0)),
                backend,
                ok,
                latency,
                error,
            )
            entry = {
                "id": source["id"],
                "ok": ok,
                "backend": backend,
                "count": len(items),
                "added": added_here,
                "auto_ingested": auto_ingested,
                "latency_ms": latency,
                "error": error,
            }
        except Exception as exc:
            entry = {
                "id": source["id"],
                "ok": False,
                "backend": None,
                "count": 0,
                "added": 0,
                "latency_ms": 0,
                "error": f"{type(exc).__name__}: {exc}",
            }
            local_error = f"{source.get('name', source['id'])}: {entry['error']}"
        with _status_lock:
            results[index] = entry
            completed = [item for item in results if item is not None]
            status["sources"] = completed
            status["added"] = sum(int(item.get("added") or 0) for item in completed)
            if local_error:
                status["error"] = (
                    f"{status['error']} | {local_error}"
                    if status.get("error") else local_error
                )
            _write_crawl_status(status)

    try:
        config = load_config()
        settings = config.get("settings", {})
        sources = [
            source
            for source in config.get("sources", [])
            if source.get("enabled") and (not only or source["id"] in only)
        ]
        results = [None] * len(sources)
        workers = min(crawl_max_workers(), len(sources)) if sources else 1
        if workers <= 1:
            for index, source in enumerate(sources):
                run_one(index, source, settings, results)
        else:
            with ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="crawl"
            ) as pool:
                futures = [
                    pool.submit(run_one, index, source, settings, results)
                    for index, source in enumerate(sources)
                ]
                for future in futures:
                    future.result()
    except Exception as exc:
        with _status_lock:
            message = f"{type(exc).__name__}: {exc}"
            status["error"] = (
                f"{status['error']} | {message}" if status.get("error") else message
            )
    finally:
        _release_crawl_lock(lock_owner)
        with _status_lock:
            status["running"] = False
            status["finished_at"] = now_iso()
            _write_crawl_status(status)
        try:
            _record_crawl_run(status, started_dt, docs_before)
        except Exception as exc:
            print(f"[crawl] 写 crawl_runs 失败（忽略）：{exc}")

    return {"status": "done", "added": status["added"]}


def _document_count():
    conn = get_connection()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
    finally:
        conn.close()


def _record_crawl_run(status, started_dt, docs_before):
    """写一行 crawl_runs：fetched=源返回总数，new_items=去重新增，ingested=本轮期间新增文档。"""
    sources = [s for s in (status.get("sources") or []) if isinstance(s, dict)]
    fetched = sum(int(s.get("count") or 0) for s in sources)
    ok = sum(1 for s in sources if s.get("ok"))
    try:
        docs_after = _document_count()
        ingested = max(0, docs_after - int(docs_before or 0))
    except Exception:
        ingested = 0
    auto_count = sum(int(s.get("auto_ingested") or 0) for s in sources)
    ingested = max(ingested, auto_count)
    try:
        duration_ms = int((datetime.now(timezone.utc) - started_dt).total_seconds() * 1000)
    except Exception:
        duration_ms = 0
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO crawl_runs (started_at, finished_at, fetched, new_items, ingested, "
            "ok_sources, failed_sources, duration_ms, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (status.get("started_at"), status.get("finished_at"), fetched,
             int(status.get("added") or 0), ingested, ok, max(0, len(sources) - ok),
             duration_ms, (status.get("error") or "")[:500]),
        )
        conn.commit()
    finally:
        conn.close()


def list_crawl_runs(limit=20):
    conn = get_connection()
    try:
        n = max(1, min(int(limit or 20), 200))
        rows = conn.execute(
            "SELECT id, started_at, finished_at, fetched, new_items, ingested, "
            "ok_sources, failed_sources, duration_ms, error FROM crawl_runs "
            "ORDER BY id DESC LIMIT ?", (n,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def crawl_status():
    """当前抓取状态（读 crawl_status 表，多 worker 看到同一份）。"""
    return _read_crawl_status()


def _crawl_lock_active():
    """crawl_lock 当前是否被某个未过期的 owner 持有。"""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT owner, expires_at FROM crawl_lock WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    if not row or not row["owner"] or not row["expires_at"]:
        return False
    return row["expires_at"] >= now_iso()


def recover_crawl_status():
    """启动时清理残留的 running：上次进程中途退出但锁已释放/过期 → 标回未运行。

    返回是否做了清理（True 表示发现并修正了残留状态）。
    """
    status = _read_crawl_status()
    if not status["running"] or _crawl_lock_active():
        return False
    status["running"] = False
    status["finished_at"] = now_iso()
    if not status.get("error"):
        status["error"] = "上次抓取中断（进程退出时未完成）"
    with _status_lock:
        _write_crawl_status(status)
    return True


# ---------------------------------------------------------------- 打分

NEUTRAL_ENGAGEMENT = 0.35


def _normalize_engagement(rows):
    """把互动量按"每个源自己的最高值"归一化。

    不同平台量纲差太远：CSDN 阅读数上万、HN 点数几十、arXiv 没有互动。
    直接用绝对值的话，CSDN 会永远霸榜，HN 永远进不了前十。
    归一化后每个源的头条都能拿到 1.0，再靠多源佐证和权重拉开差距。
    """
    tops = {}
    for row in rows:
        value = float(row["engagement"] or 0)
        if value > tops.get(row["source_id"], 0):
            tops[row["source_id"]] = value

    normalized = {}
    for row in rows:
        top = tops.get(row["source_id"], 0)
        value = float(row["engagement"] or 0)
        if top <= 0:
            # 这个源没有互动信号（arXiv/纯 RSS），给中性值
            normalized[row["id"]] = NEUTRAL_ENGAGEMENT
        else:
            normalized[row["id"]] = min(
                1.0, math.log10(1 + value) / math.log10(1 + top)
            )
    return normalized


def _cluster(rows):
    """按标题相似度把"同一件事"合并成一组。"""
    clusters = []
    for row in rows:
        normalized = norm_title(row["title"])

        placed = False
        for cluster in clusters:
            if SequenceMatcher(None, normalized, cluster["norm"]).ratio() >= 0.72:
                cluster["items"].append(row)
                placed = True
                break
            if (
                row["title_simhash"]
                and cluster["simhash"]
                and hamming(row["title_simhash"], cluster["simhash"]) <= 4
            ):
                cluster["items"].append(row)
                placed = True
                break

        if not placed:
            clusters.append(
                {
                    "norm": normalized,
                    "simhash": row["title_simhash"],
                    "items": [row],
                }
            )
    return clusters


def _score(items, weights, now, normalized):
    """score = 0.45*多源佐证 + 0.30*互动量 + 0.25*时效，再乘源权重。"""
    source_ids = {item["source_id"] for item in items}
    corroboration = min(1.0, 0.25 + 0.25 * (len(source_ids) - 1))

    engagement = max(
        normalized.get(item["id"], NEUTRAL_ENGAGEMENT) for item in items
    )

    newest = max(datetime.fromisoformat(item["published_at"]) for item in items)
    age_hours = max(0.0, (now - newest).total_seconds() / 3600)
    recency = math.exp(-age_hours / 24.0)

    weight = max(weights.get(source_id, 1.0) for source_id in source_ids)

    base = 0.45 * corroboration + 0.30 * engagement + 0.25 * recency
    return round(base * weight, 4)


def list_hotspots(hours=24, limit=20, per_source_cap=None):
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, source_id, title, url, published_at, engagement,
                   summary, title_simhash, document_id
            FROM items
            WHERE published_at >= ?
            ORDER BY published_at DESC
            LIMIT 400
            """,
            (since,),
        ).fetchall()
        coverage_row = conn.execute(
            """
            SELECT COUNT(*) AS recent_items,
                   COUNT(document_id) AS indexed_items,
                   COUNT(DISTINCT document_id) AS indexed_documents
            FROM items
            WHERE published_at >= ?
            """,
            (since,),
        ).fetchone()
    finally:
        conn.close()

    recent_items = int(coverage_row["recent_items"] or 0)
    indexed_items = int(coverage_row["indexed_items"] or 0)
    indexed_documents = int(coverage_row["indexed_documents"] or 0)

    weights = {
        source["id"]: float(source.get("weight", 1.0))
        for source in load_config().get("sources", [])
    }
    now = datetime.now(timezone.utc)
    normalized = _normalize_engagement(rows)

    results = []
    for cluster in _cluster(rows):
        items = cluster["items"]
        lead = items[0]
        results.append(
            {
                "title": lead["title"],
                "url": lead["url"],
                "score": _score(items, weights, now, normalized),
                "sources": sorted({item["source_id"] for item in items}),
                "count": len(items),
                "published_at": max(item["published_at"] for item in items),
                "document_id": lead["document_id"],
                "items": [
                    {
                        "id": item["id"],
                        "source_id": item["source_id"],
                        "title": item["title"],
                        "url": item["url"],
                        "engagement": item["engagement"],
                        "document_id": item["document_id"],
                    }
                    for item in items
                ],
            }
        )

    results.sort(key=lambda entry: entry["score"], reverse=True)

    # 单源配额：只有 CSDN 这类站有互动数据，其他源天生吃亏。
    # 不限制的话 CSDN 会占满整个榜单，所以每个源最多占 1/3。
    if per_source_cap is None:
        per_source_cap = max(1, math.ceil(limit / 3))

    picked = []
    overflow = []
    for entry in results:
        lead_source = entry["sources"][0]
        used = sum(1 for item in picked if item["sources"][0] == lead_source)
        (picked if used < per_source_cap else overflow).append(entry)

    for entry in overflow:
        if len(picked) >= limit:
            break
        picked.append(entry)

    picked = picked[:limit]

    return {
        "hours": hours,
        "per_source_cap": per_source_cap,
        "total_items": len(rows),
        "total_clusters": len(results),
        "coverage": {
            "window_hours": hours,
            "recent_items": recent_items,
            "indexed_items": indexed_items,
            "indexed_documents": indexed_documents,
            "index_rate": round(indexed_items / recent_items, 4) if recent_items else 0.0,
        },
        "hotspots": picked,
    }


def list_source_health():
    """每个源的配置 + 最近一次运行结果。"""
    config = load_config()
    conn = get_connection()
    try:
        rows = {
            row["source_id"]: row
            for row in conn.execute("SELECT * FROM sources").fetchall()
        }
    finally:
        conn.close()

    result = []
    for source in config.get("sources", []):
        state = rows.get(source["id"])
        result.append(
            {
                "id": source["id"],
                "name": source.get("name", source["id"]),
                "enabled": bool(source.get("enabled")),
                "weight": float(source.get("weight", 1.0)),
                "note": source.get("note", ""),
                "ok": None if state is None else bool(state["ok"]),
                "backend": None if state is None else state["backend"],
                "latency_ms": None if state is None else state["latency_ms"],
                "last_run_at": None if state is None else state["last_run_at"],
                "last_error": None if state is None else state["last_error"],
            }
        )
    return {"sources": result}


# ---------------------------------------------------------------- 收录

def fetch_article_text(url, fallback=""):
    """兼容旧调用：只走本地抓取。完整后端链见 backend/extract.py。"""
    return extract_text.extract_local(url, fallback)


# 同一时间只跑一个收录：本地 Ollama 并发反而更慢，还会拖垮 embedding
_ingest_worker = threading.Lock()


def _task_row_to_dict(row):
    """把 ingest_tasks 一行转成前端兼容的字典（note 反序列化、0/1 转 bool）。"""
    if row is None:
        return None
    note = None
    if row["note"]:
        try:
            note = json.loads(row["note"])
        except (json.JSONDecodeError, TypeError):
            note = None
    return {
        "running": bool(row["running"]),
        "document_id": row["document_id"],
        "chunks": row["chunks"],
        "note": note,
        "error": row["error"] or "",
        "needs_text": bool(row["needs_text"]),
        "reason": row["reason"] or "",
        "extract_backend": row["extract_backend"] or "",
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


def _write_task(item_id, **fields):
    """UPSERT 一条收录任务状态。note 自动 JSON 化，bool 自动转 0/1。

    用 INSERT ... ON CONFLICT DO UPDATE，多 worker 下也安全（原子写）。
    """
    if "note" in fields:
        note = fields["note"]
        fields["note"] = json.dumps(note, ensure_ascii=False) if note is not None else None
    for bool_key in ("running", "needs_text"):
        if bool_key in fields and isinstance(fields[bool_key], bool):
            fields[bool_key] = int(fields[bool_key])

    columns = ", ".join(fields.keys())
    placeholders = ", ".join("?" for _ in fields)
    updates = ", ".join(f"{k} = excluded.{k}" for k in fields)
    sql = (
        f"INSERT INTO ingest_tasks (item_id, {columns}) "
        f"VALUES (?, {placeholders}) "
        f"ON CONFLICT(item_id) DO UPDATE SET {updates}"
    )
    conn = get_connection()
    try:
        conn.execute(sql, (item_id, *fields.values()))
        conn.commit()
    finally:
        conn.close()


def _read_task(item_id):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM ingest_tasks WHERE item_id = ?", (item_id,)
        ).fetchone()
    finally:
        conn.close()
    return _task_row_to_dict(row)


def recover_ingest_tasks():
    """启动时调用：把上次进程崩溃残留的 running=1 任务标成未完成。

    返回清理掉的数量（调试可打印）。
    """
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE ingest_tasks SET running = 0, "
            "error = '进程重启，任务未完成' WHERE running = 1"
        )
        n = cursor.rowcount
        conn.commit()
    finally:
        conn.close()
    return n


def start_ingest(item_id, manual_text="", user_id=0, space_id=0):
    """后台收录：立刻返回，前端轮询状态。

    实测一条 9000 字的文章要 130 秒左右（38 个 chunk 要逐个算向量），
    同步接口必然超时，所以必须丢到线程里跑。

    manual_text：用户手动粘贴的正文，给了就跳过自动抓取。
    user_id：收录出来的文档归谁（多用户数据隔离；默认 0 = 本地默认用户）。
    """
    state = _read_task(item_id)
    if state and state["running"]:
        return {"status": "running", "item_id": item_id}

    _write_task(
        item_id,
        running=True,
        document_id=None,
        chunks=0,
        note=None,
        error="",
        needs_text=False,
        reason="",
        extract_backend="",
        started_at=now_iso(),
        finished_at=None,
    )

    # 有 Redis 队列（MKAI_REDIS_URL）→ 丢队列，worker 进程去做；没有 → 线程（默认）
    from backend import task_queue
    if task_queue.enabled():
        task_queue.enqueue("ingest", item_id=item_id, manual_text=manual_text,
                           user_id=user_id, space_id=space_id)
    else:
        threading.Thread(
            target=_run_ingest,
            args=(item_id, manual_text, user_id, space_id),
            daemon=True,
        ).start()
    return {"status": "started", "item_id": item_id}


def _run_ingest(item_id, manual_text="", user_id=0, space_id=0):
    try:
        with _ingest_worker:
            result = ingest_item(item_id, manual_text=manual_text, user_id=user_id,
                                 space_id=space_id)
        _write_task(
            item_id,
            running=False,
            document_id=result["document_id"],
            chunks=result["chunks"],
            note=result["note"],
            extract_backend=result["extract_backend"],
            finished_at=now_iso(),
        )
    except extract_text.ExtractFailed as exc:
        # 抓不到正文，但不是错误：前端弹"粘贴正文"让用户补
        _write_task(
            item_id,
            running=False,
            needs_text=True,
            reason=exc.reason,
            error="",
            finished_at=now_iso(),
        )
    except Exception as exc:
        _write_task(
            item_id,
            running=False,
            error=str(exc),
            finished_at=now_iso(),
        )


def ingest_status(item_id):
    state = _read_task(item_id)
    if state is None:
        return {"item_id": item_id, "running": False, "unknown": True}
    return {"item_id": item_id, **state}


def ingest_item(item_id, manual_text="", user_id=0, space_id=0):
    """把一条热点真正收录进知识库：抓正文 -> 切片向量 -> 生成笔记。

    manual_text 非空时直接用它（用户在界面上粘贴的正文），
    否则按 extract.py 的后端链自动抓。
    user_id → 生成的文档归该用户（多用户数据隔离，默认 0）。
    """
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    finally:
        conn.close()

    if row is None:
        raise ValueError("条目不存在")
    if row["document_id"]:
        raise ValueError("这条已经收录过了")

    # 收录前相似去重：同一事件不同 URL 的标题相似时跳过，指向原文档
    from backend import dedupe
    similar = dedupe.find_similar_document(user_id, row["title"] or "",
                                           source_url=row["url"])
    if similar:
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE items SET document_id = ? WHERE id = ?",
                (similar["document_id"], item_id),
            )
            conn.commit()
        finally:
            conn.close()
        return {
            "document_id": similar["document_id"],
            "chunks": 0,
            "note": None,
            "extract_backend": "duplicate",
            "duplicate": True,
            "similarity": similar["similarity"],
            "title": similar["title"],
        }

    manual_text = (manual_text or "").strip()
    if len(manual_text) >= extract_text.MIN_TEXT_LENGTH:
        text, extract_backend = manual_text, "manual"
    else:
        # 抓不到会抛 ExtractFailed，由 _run_ingest 转成"需要粘贴正文"
        text, extract_backend = extract_text.extract_article(
            row["url"], row["summary"]
        )

    from backend.chunk_service import save_document_chunks

    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO documents (filename, content, source_url, title, user_id, enrich, space_id)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (row["title"][:100], text, row["url"], row["title"], user_id, int(space_id or 0)),
        )
        document_id = cursor.lastrowid
        conn.commit()
    finally:
        conn.close()

    total_chunks = save_document_chunks(document_id, text)

    # 内容理解 Agent：后台生成笔记 + 主线判定（热点也走同一套，不阻塞）
    from backend import ingest_pipeline
    ingest_pipeline.start_analyze(document_id, row["title"], text, user_id)

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE items SET document_id = ? WHERE id = ?", (document_id, item_id)
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "document_id": document_id,
        "chunks": total_chunks,
        "note": None,          # 笔记后台生成，前端轮询 /documents/{id}/enrich
        "extract_backend": extract_backend,
    }
