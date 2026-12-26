"""桌面启动器默认入口：网页版快捷方式打开 React 新前端，而不是旧版问答页。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_launcher():
    path = ROOT / "scripts" / "desktop.py"
    spec = importlib.util.spec_from_file_location("mkai_desktop_launcher", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_desktop_launcher_defaults_to_new_react_frontend():
    launcher = _load_launcher()
    assert launcher.FRONTEND_URL == "http://127.0.0.1:5500/v2/index.html#/knowledge"
    assert launcher.NEW_FRONTEND_URL == launcher.FRONTEND_URL
    assert launcher.LEGACY_URL == "http://127.0.0.1:5500/index.html"
    assert launcher.LEGACY_URL != launcher.FRONTEND_URL


def test_desktop_launcher_keeps_no_browser_and_legacy_links():
    source = (ROOT / "scripts" / "desktop.py").read_text(encoding="utf-8")
    assert "--no-browser" in source
    assert "旧版问答" in source
    assert "旧版知识库" in source
    assert "webbrowser.open(FRONTEND_URL)" in source
