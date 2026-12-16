"""视频源：把视频的字幕变成带时间戳的文本，供入库/问答用。

两条路：
1. `fetch_subtitles(url)` —— 用 yt-dlp 抓 YouTube（及其它 yt-dlp 支持的站）的字幕
2. `parse_subtitle_text(text)` —— 解析 SRT / VTT 字幕文本（离线也能用，例如上传字幕文件）

最后都转成「带时间戳的文本」：
    [01:23] 这句说了什么
    [01:26] 下一句
"""

import re


# ---------------------------------------------------------------- 字幕解析

_TIME_LINE = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})(?:[.,](?P<ms>\d{1,3}))?\s*-->\s*"
    r"(?P<h2>\d{1,2}):(?P<m2>\d{2}):(?P<s2>\d{2})(?:[.,]\d{1,3})?"
)


def _seconds(h, m, s):
    return int(h) * 3600 + int(m) * 60 + int(s)


def _fmt(sec):
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def parse_subtitle_text(text):
    """解析 SRT/VTT 字幕文本 → [{'start': 秒, 'end': 秒, 'text': '...'}, ...]"""
    if not text:
        return []

    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    entries = []
    for block in blocks:
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        if not lines:
            continue
        time_match = None
        time_idx = None
        for i, ln in enumerate(lines):
            m = _TIME_LINE.search(ln)
            if m:
                time_match = m
                time_idx = i
                break
        if not time_match:
            continue  # WEBVTT 头 / 序号行没有时间就不算

        start = _seconds(time_match["h"], time_match["m"], time_match["s"])
        end = _seconds(time_match["h2"], time_match["m2"], time_match["s2"])

        # 时间行之后的所有行是字幕文本；去掉 VTT 的 <c> 等标签
        body = " ".join(lines[time_idx + 1:])
        body = re.sub(r"<[^>]+>", "", body).strip()
        if body:
            entries.append({"start": start, "end": end, "text": body})
    return entries


def subtitle_to_text(entries):
    """把字幕条目拼成带时间戳的文本（入库正文）。"""
    lines = []
    for e in entries:
        lines.append(f"[{_fmt(e['start'])}] {e['text']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- yt-dlp 抓取

def _pick_subtitle_lang(subs, priority=("zh-Hans", "zh-CN", "zh", "en")):
    """从 {lang: [...]} 里挑一个语言。返回 lang 名或 None。"""
    for lang in priority:
        if lang in subs:
            return lang
    # 前缀匹配（比如 zh-Hans-CN 之类）
    for lang in subs:
        low = lang.lower()
        for p in priority:
            if low.startswith(p.lower()):
                return lang
    return list(subs)[0] if subs else None


def fetch_subtitles(url, lang_priority=("zh-Hans", "zh-CN", "zh", "en")):
    """用 yt-dlp 抓取视频的字幕。

    返回 dict：{title, uploader, duration, language, entries, text}
    失败会 raise（ValueError 或 yt_dlp 异常）。
    """
    try:
        import yt_dlp
    except ImportError:
        raise ValueError("没有安装 yt-dlp，无法抓视频字幕")

    # 1) 先用 extract_info 拿元数据 + 看有哪些字幕
    opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 15,
        "retries": 0,
        "extractor_retries": 0,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    title = info.get("title") or url
    uploader = info.get("uploader") or ""
    duration = info.get("duration") or 0

    # 2) 取字幕内容：优先人工字幕，其次自动字幕
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    pool = subs if subs else auto
    if not pool:
        raise ValueError("这个视频没有字幕")

    lang = _pick_subtitle_lang(pool, lang_priority)
    tracks = pool.get(lang) or []
    if not tracks:
        raise ValueError(f"没有 {lang} 字幕轨")

    # 每种轨道有 url 指向字幕文件（json3 / vtt 等），优先 vtt
    vtt = None
    for track in tracks:
        ext = (track.get("ext") or "").lower()
        if ext in ("vtt", "srv3", "srv2", "srv1", "ttml"):
            vtt = track.get("url")
            if ext == "vtt":
                break
    if not vtt:
        vtt = tracks[0].get("url")

    import urllib.request
    with urllib.request.urlopen(vtt, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")

    entries = parse_subtitle_text(raw)
    return {
        "title": title,
        "uploader": uploader,
        "duration": duration,
        "language": lang,
        "entries": entries,
        "text": subtitle_to_text(entries),
    }
