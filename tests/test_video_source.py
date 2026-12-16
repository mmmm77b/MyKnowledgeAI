"""视频源（yt-dlp 字幕）的解析/选择测试（不联网）。"""

from backend import video_source, doc_parse

SRT_SAMPLE = """1
00:00:01,000 --> 00:00:03,500
Hello world

2
00:00:04,000 --> 00:00:06,000
Second line here
"""

VTT_SAMPLE = """WEBVTT

00:00:01.000 --> 00:00:03.000
<c>Hello</c> there

00:01:02.500 --> 00:01:04.000
Another line
"""


def test_parse_srt():
    entries = video_source.parse_subtitle_text(SRT_SAMPLE)
    assert len(entries) == 2
    assert entries[0]["start"] == 1
    assert entries[0]["end"] == 3
    assert entries[0]["text"] == "Hello world"
    assert entries[1]["text"] == "Second line here"


def test_parse_vtt_strips_tags():
    entries = video_source.parse_subtitle_text(VTT_SAMPLE)
    assert len(entries) == 2
    assert entries[0]["text"] == "Hello there"
    assert entries[1]["start"] == 62


def test_subtitle_to_text_has_timestamps():
    entries = video_source.parse_subtitle_text(SRT_SAMPLE)
    text = video_source.subtitle_to_text(entries)
    assert "[00:01] Hello world" in text
    assert "[00:04] Second line here" in text


def test_pick_subtitle_lang_priority():
    subs = {"en": [], "zh-Hans": [], "ja": []}
    assert video_source._pick_subtitle_lang(subs) == "zh-Hans"
    assert video_source._pick_subtitle_lang({"en": [], "ja": []}) == "en"
    assert video_source._pick_subtitle_lang({"ja": []}) == "ja"
    assert video_source._pick_subtitle_lang({}) is None


def test_doc_parse_accepts_subtitle_files():
    txt = doc_parse.extract_text("a.srt", SRT_SAMPLE.encode("utf-8"))
    assert "Hello world" in txt
    assert "[00:01]" in txt

    txt2 = doc_parse.extract_text("a.vtt", VTT_SAMPLE.encode("utf-8"))
    assert "Another line" in txt2


def test_fetch_subtitles_with_monkeypatch(monkeypatch):
    """用假 yt_dlp 的 extract_info + 假 urlopen 走通 fetch_subtitles。"""

    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download=False):
            return {
                "title": "测试视频",
                "uploader": "someone",
                "duration": 100,
                "subtitles": {"en": [{"ext": "vtt", "url": "https://example.com/sub.vtt"}]},
                "automatic_captions": {},
            }

    import sys, types
    fake_mod = types.ModuleType("yt_dlp")
    fake_mod.YoutubeDL = FakeYDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_mod)

    class FakeResp:
        def __init__(self, data): self._data = data
        def read(self): return self._data
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class FakeUrlopen:
        def __init__(self, url, timeout=30): pass
        def __call__(self, *a, **k): return FakeResp(VTT_SAMPLE.encode())

    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: FakeResp(VTT_SAMPLE.encode()))

    out = video_source.fetch_subtitles("https://example.com/v")
    assert out["title"] == "测试视频"
    assert out["language"] == "en"
    assert "Hello there" in out["text"]
