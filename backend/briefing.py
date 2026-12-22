"""AI 行业资讯简报：聚合热点事件 + 可选 LLM 摘要 + 保存到知识库。

数据来自 hotspot.list_hotspots（多源抓取 + 聚类 + 打分），不额外抓取。
LLM 只负责概括 headline / overview / key_points，失败时退回规则摘要，不阻断。
保存到知识库时把 Markdown 作为文档入库并切片向量，便于后续 RAG 检索。
"""

import hashlib
import json
import re
from datetime import datetime

from backend import hotspot
from backend.chunk_service import save_document_chunks
from backend.database import get_connection
from backend.llm import chat_with_llm
from backend.logging_utils import get_logger

log = get_logger("briefing")

BRIEFING_PROMPT = """你是一个 AI 行业资讯编辑。下面是最近 {hours} 小时从多个来源抓取并聚合出的热点事件：
{events}

请只依据这些事件写一份简洁的中文简报，只输出一个 JSON 对象，不要输出其他文字或代码块：
{{"headline": "一句话总标题（30 字内）", "overview": "2-3 句话概括本期最重要的趋势（120 字内）", "key_points": ["要点1", "要点2", "要点3"]}}

要求：
1. 只依据上面的事件，不要编造未出现的产品、数据或结论。
2. key_points 3 到 5 条，每条 60 字内，说明重要事件及其影响。
3. 使用中文。
"""


def _extract_json(raw):
    """从模型输出里提取 JSON 对象；失败返回 None。"""
    if not raw:
        return None
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        try:
            data = json.loads(re.sub(r",\s*([}\]])", r"\1", text[start:end + 1]))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def _fallback_summary(hotspots, hours, item_count):
    top_titles = [h["title"] for h in hotspots[:3]]
    return {
        "headline": f"AI 行业简报（近 {hours} 小时）",
        "overview": f"过去 {hours} 小时共采集 {item_count} 条资讯，聚合为 {len(hotspots)} 个热点事件。",
        "key_points": top_titles,
    }


def _llm_summary(hotspots, hours, item_count):
    """调模型生成摘要；任何失败都退回规则摘要（返回 (summary, used_llm)）。"""
    events = json.dumps([
        {"title": h["title"], "sources": h["sources"], "count": h["count"],
         "published_at": h["published_at"]}
        for h in hotspots[:15]
    ], ensure_ascii=False)
    prompt = BRIEFING_PROMPT.format(hours=hours, events=events)
    try:
        raw = chat_with_llm(prompt, think=False)
    except Exception as exc:
        log.warning("简报 LLM 摘要失败，退回规则摘要：%s", exc)
        return _fallback_summary(hotspots, hours, item_count), False

    data = _extract_json(raw)
    fallback = _fallback_summary(hotspots, hours, item_count)
    if not data:
        return fallback, False

    headline = str(data.get("headline") or "").strip() or fallback["headline"]
    overview = str(data.get("overview") or "").strip() or fallback["overview"]
    points = data.get("key_points")
    key_points = []
    if isinstance(points, list):
        key_points = [str(p).strip() for p in points if str(p).strip()][:5]
    if not key_points:
        key_points = fallback["key_points"]
    return {"headline": headline, "overview": overview, "key_points": key_points}, True


def _render_markdown(result):
    lines = [f"# {result['headline']}", ""]
    lines.append(
        f"> {result['date']} · 统计窗口：过去 {result['hours']} 小时 · "
        f"原始资讯 {result['item_count']} 条 · 热点事件 {result['cluster_count']} 个"
    )
    lines.append("")
    if result["overview"]:
        lines.extend(["## 摘要", "", result["overview"], ""])
    if result["key_points"]:
        lines.extend(["## 要点", ""])
        lines.extend(f"- {point}" for point in result["key_points"])
        lines.append("")
    lines.extend(["## 热点事件", ""])
    if not result["items"]:
        lines.append("过去窗口内没有采集到资讯。")
    for index, item in enumerate(result["items"], 1):
        sources = "、".join(item["sources"])
        lines.append(f"{index}. **{item['title']}**")
        lines.append(f"   - 来源：{sources} · 多源 {item['count']} 条 · 热度 {item['score']}")
        lines.append(f"   - 链接：{item['url']}")
    lines.append("")
    return "\n".join(lines)


def generate_briefing(hours=24, limit=15, use_llm=True):
    """生成简报 dict（不落库）。没有资讯时也返回结构完整的空简报。"""
    hours = max(1, min(int(hours or 24), 720))
    limit = max(1, min(int(limit or 15), 50))

    data = hotspot.list_hotspots(hours=hours, limit=limit)
    hotspots = data.get("hotspots") or []
    item_count = int(data.get("total_items") or 0)
    cluster_count = int(data.get("total_clusters") or 0)

    if hotspots:
        if use_llm:
            summary, used_llm = _llm_summary(hotspots, hours, item_count)
        else:
            summary, used_llm = _fallback_summary(hotspots, hours, item_count), False
    else:
        summary = {
            "headline": f"AI 行业简报（近 {hours} 小时）",
            "overview": f"过去 {hours} 小时没有采集到新的资讯。",
            "key_points": [],
        }
        used_llm = False

    items = [
        {
            "title": h["title"],
            "url": h["url"],
            "sources": h["sources"],
            "count": h["count"],
            "score": round(float(h["score"]), 3),
            "published_at": h["published_at"],
            "document_id": h.get("document_id"),
        }
        for h in hotspots
    ]
    result = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "hours": hours,
        "item_count": item_count,
        "cluster_count": cluster_count,
        "llm": used_llm,
        "headline": summary["headline"],
        "overview": summary["overview"],
        "key_points": summary["key_points"],
        "items": items,
    }
    result["markdown"] = _render_markdown(result)
    return result


def save_briefing_result(user_id, result):
    """把已生成的简报保存为知识库文档（同用户同名/同内容去重）。"""
    markdown = result["markdown"]
    title = f"AI 行业简报 · {result['date']}（近 {result['hours']} 小时）"
    md5 = hashlib.md5(markdown.encode("utf-8")).hexdigest()

    conn = get_connection()
    try:
        dup = conn.execute(
            "SELECT id, title FROM documents WHERE user_id = ? AND (title = ? OR md5 = ?)",
            (user_id, title, md5),
        ).fetchone()
    finally:
        conn.close()
    if dup:
        return {"duplicate": True, "document_id": dup["id"], "title": dup["title"],
                "total_chunks": 0, "message": "知识库已有同名简报，已跳过",
                "date": result["date"]}

    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO documents
                (filename, content, source_url, user_id, title, summary, status, md5, enrich)
            VALUES (?, ?, '', ?, ?, ?, 'active', ?, 'done')
            """,
            (title[:100], markdown, user_id, title, result["overview"], md5),
        )
        document_id = cursor.lastrowid
        conn.commit()
    finally:
        conn.close()

    total_chunks = save_document_chunks(document_id, markdown)
    return {
        "duplicate": False,
        "document_id": document_id,
        "title": title,
        "total_chunks": total_chunks,
        "message": "简报已保存到知识库",
        "date": result["date"],
    }


def save_briefing(user_id=0, hours=24, limit=15, use_llm=True):
    """生成简报并保存为知识库文档（同用户同名去重）。"""
    result = generate_briefing(hours=hours, limit=limit, use_llm=use_llm)
    return save_briefing_result(user_id, result)
