"""环境体检：一条命令查出"为什么跑不起来"。

用法：
    .venv\\Scripts\\python.exe scripts\\doctor.py

每一项都会给出 通过 / 警告 / 失败，失败项会附上具体怎么修。
退出码：0 = 没有失败项；1 = 有失败项（可给脚本用）。
"""

import json
import os
import shutil
import socket
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BACKEND_PORT = 8000
FRONTEND_PORT = 5500
OLLAMA_PORT = 11434
CHAT_MODEL = "qwen3:8b"
EMBED_MODEL = "bge-m3"

results = []


def data_dir():
    """数据目录：MKAI_DATA_DIR 优先，否则项目下 data/（与后端 database.data_dir 一致）。"""
    env = os.environ.get("MKAI_DATA_DIR", "").strip()
    return Path(env) if env else (ROOT / "data")


def ok(name, detail=""):
    results.append(("ok", name, detail, ""))


def warn(name, detail, fix):
    results.append(("warn", name, detail, fix))


def fail(name, detail, fix):
    results.append(("fail", name, detail, fix))


def port_open(port, host="127.0.0.1", timeout=0.5):
    with socket.socket() as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def http_get(url, timeout=5):
    """返回 (状态码, 文本)。连不上返回 (None, 错误信息)。"""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, str(exc)
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------- 各项检查

def check_python():
    version = sys.version_info
    text = f"{version.major}.{version.minor}.{version.micro}"
    if version >= (3, 10):
        ok("Python 版本", text)
    else:
        fail("Python 版本过低", text, "需要 3.10 以上，推荐 3.13")


def check_venv():
    in_venv = sys.prefix != sys.base_prefix
    venv_dir = ROOT / ".venv"
    if in_venv:
        ok("虚拟环境", str(Path(sys.prefix).name))
    elif venv_dir.exists():
        warn("没在虚拟环境里运行",
             "当前用的是系统 Python",
             "先执行 .venv\\Scripts\\Activate.ps1 再跑")
    else:
        fail("缺少虚拟环境", str(venv_dir),
             "在项目根目录执行：python -m venv .venv")


def check_dependencies():
    required = {
        "fastapi": "接口框架",
        "uvicorn": "服务启动",
        "requests": "HTTP 请求",
        "multipart": "文件上传",
        "pytest": "测试",
    }
    missing = []
    for module in required:
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    if missing:
        fail("依赖没装齐", "缺: " + ", ".join(missing),
             "执行：.venv\\Scripts\\pip install -r requirements.txt")
    else:
        ok("Python 依赖", f"{len(required)} 项全部就绪")


def check_ollama_service():
    if port_open(OLLAMA_PORT):
        ok("Ollama 服务", f"127.0.0.1:{OLLAMA_PORT}")
        return True
    fail("Ollama 没在运行", f"127.0.0.1:{OLLAMA_PORT} 连不上",
         "启动 Ollama（开始菜单搜索 Ollama），或在终端执行 ollama serve")
    return False


def check_models(ollama_up):
    if not ollama_up:
        return
    status, body = http_get(f"http://127.0.0.1:{OLLAMA_PORT}/api/tags")
    if status != 200:
        fail("读不到 Ollama 模型列表", body[:80], "重启 Ollama 后重试")
        return

    try:
        installed = {m.get("name", "") for m in json.loads(body).get("models", [])}
    except json.JSONDecodeError:
        fail("Ollama 返回的不是合法 JSON", body[:80], "重启 Ollama 后重试")
        return

    for model, usage in ((CHAT_MODEL, "对话/笔记"), (EMBED_MODEL, "向量化")):
        if model in installed:
            ok(f"模型 {model}", usage)
            continue

        base, _, tag = model.partition(":")
        similar = sorted(n for n in installed if n.split(":")[0] == base)
        if not similar:
            fail(f"缺少模型 {model}", usage, f"执行：ollama pull {model}")
        elif not tag:
            # 请求没指定标签（如 bge-m3），装的是 bge-m3:latest 就算对
            ok(f"模型 {model}", f"{usage}（匹配 {similar[0]}）")
        else:
            warn(f"模型 {model} 不完全匹配",
                 f"装的是 {', '.join(similar)}",
                 f"如果显存不够可忽略；否则执行 ollama pull {model}")


def check_data_dir():
    path = data_dir()
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".doctor_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception as exc:
        fail("数据目录不可写", f"{path}: {type(exc).__name__}: {exc}",
             "检查 MKAI_DATA_DIR 路径和目录权限")
        return
    detail = str(path)
    if os.environ.get("MKAI_DATA_DIR", "").strip():
        detail += "（来自 MKAI_DATA_DIR）"
    ok("数据目录", detail)


def check_sources_config():
    path = data_dir() / "sources.json"
    if not path.exists():
        fail("缺少 sources.json", str(path),
             "从 GitHub 重新拉取该文件，或 git checkout data/sources.json")
        return
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail("sources.json 不是合法 JSON", str(exc)[:80],
             "检查文件内容，或用 git checkout 恢复")
        return

    sources = config.get("sources", [])
    enabled = [s for s in sources if s.get("enabled")]
    if not sources:
        fail("没有配置任何采集源", "sources 为空",
             "在「抓取设置」页面添加源，或编辑 data/sources.json")
    elif not enabled:
        warn("所有采集源都被关掉了", f"共 {len(sources)} 个，启用 0 个",
             "在「抓取设置」页面打开至少一个源")
    else:
        ok("采集源配置", f"{len(enabled)}/{len(sources)} 个启用")


def _latest_schema_version():
    """当前代码期望的最新 schema 版本（读 backend.database.MIGRATIONS）。"""
    try:
        from backend.database import MIGRATIONS
        return max(version for version, _name, _fn in MIGRATIONS)
    except Exception:
        return None


def check_database():
    path = data_dir() / "knowledge.db"
    if not path.exists():
        warn("数据库还不存在", str(path),
             "正常：首次启动后端会自动创建")
        return
    try:
        conn = sqlite3.connect(path)
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        counts = {}
        for table in ("documents", "chunks", "items"):
            if table in tables:
                counts[table] = conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
        schema_version = 0
        if "schema_migrations" in tables:
            row = conn.execute(
                "SELECT MAX(version) FROM schema_migrations"
            ).fetchone()
            schema_version = int(row[0] or 0) if row else 0
        conn.close()
    except Exception as exc:
        fail("数据库打不开", str(exc)[:80],
             "确认文件没被占用；必要时删掉它让后端重建（会丢数据）")
        return

    expected = {"documents", "chunks", "items", "sources", "scheduler_state"}
    missing = expected - tables
    if missing:
        warn("数据库缺表", ", ".join(sorted(missing)),
             "启动一次后端会自动补建")
    else:
        ok("数据库",
           f"文档 {counts.get('documents', 0)} / "
           f"片段 {counts.get('chunks', 0)} / "
           f"热点 {counts.get('items', 0)} / "
           f"schema v{schema_version}")

    latest = _latest_schema_version()
    if latest and schema_version < latest:
        warn("数据库 schema 版本落后",
             f"当前 v{schema_version}，最新 v{latest}",
             "启动一次后端会自动跑迁移；可先备份数据库")


def _sqlite_caps():
    """探测 SQLite 能力：FTS5 关键词索引、sqlite-vec 向量扩展。"""
    fts5_ok = False
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE t_fts USING fts5(x)")
            fts5_ok = True
        finally:
            conn.close()
    except Exception:
        fts5_ok = False

    vec_ok = False
    try:
        import sqlite_vec
        conn = sqlite3.connect(":memory:")
        try:
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            vec_ok = True
        finally:
            try:
                conn.enable_load_extension(False)
            except Exception:
                pass
            conn.close()
    except Exception:
        vec_ok = False
    return fts5_ok, vec_ok


def check_sqlite_caps():
    fts5_ok, vec_ok = _sqlite_caps()
    if fts5_ok:
        ok("SQLite FTS5", "关键词检索可用")
    else:
        warn("SQLite 缺 FTS5", "关键词检索会降级",
             "确认所用 Python 的 sqlite3 编译了 FTS5")
    if vec_ok:
        ok("sqlite-vec", "向量 KNN 可用")
    else:
        warn("sqlite-vec 不可用", "向量检索会回退全表余弦（较慢但可用）",
             "执行 pip install sqlite-vec 后重试")


def check_security_config():
    # 鉴权（MKAI_AUTH=1；密钥来自 MKAI_AUTH_SECRET 或数据目录 .auth_secret）
    if os.environ.get("MKAI_AUTH", "0").strip() == "1":
        if os.environ.get("MKAI_AUTH_SECRET", "").strip():
            ok("鉴权已开启", "MKAI_AUTH=1（MKAI_AUTH_SECRET 已设置）")
        elif (data_dir() / ".auth_secret").exists():
            ok("鉴权已开启", "MKAI_AUTH=1（密钥来自 .auth_secret）")
        else:
            warn("鉴权已开启但密钥未显式设置", "MKAI_AUTH_SECRET 为空",
                 "首次启动会自动生成 .auth_secret；建议显式设置 MKAI_AUTH_SECRET")
    else:
        warn("未开启鉴权", "单机默认关闭（MKAI_AUTH=0）",
             "多用户或公网暴露时设置 MKAI_AUTH=1")

    # SMTP 配置（只报主机/端口/收件人数，绝不输出密码/授权码）
    host = (os.environ.get("MKAI_SMTP_HOST") or "").strip()
    to = [x.strip() for x in (os.environ.get("MKAI_SMTP_TO") or "").split(",") if x.strip()]
    if not host and not to:
        warn("SMTP 邮件推送未配置", "可选功能，站内通知照常",
             "需要邮件通知时设置 MKAI_SMTP_HOST / PORT / USER / PASSWORD / TO")
    elif not host or not to:
        missing = "MKAI_SMTP_HOST" if not host else "MKAI_SMTP_TO"
        warn("SMTP 配置不完整", f"缺少 {missing}",
             "补全 MKAI_SMTP_HOST 与 MKAI_SMTP_TO 后在设置页测试发送")
    else:
        port_env = (os.environ.get("MKAI_SMTP_PORT") or "").strip()
        port = port_env if port_env.isdigit() else "默认(465/587)"
        user = (os.environ.get("MKAI_SMTP_USER") or "").strip()
        detail = f"{host}:{port}，收件人 {len(to)} 个，" + (
            "带登录认证" if user else "无认证")
        if user and not (os.environ.get("MKAI_SMTP_PASSWORD") or "").strip():
            warn("SMTP 配置疑似缺密码",
                 detail + "（已设 MKAI_SMTP_USER 但未设 MKAI_SMTP_PASSWORD）",
                 "补全 MKAI_SMTP_PASSWORD（授权码不要写进仓库/日志）")
        else:
            ok("SMTP 邮件推送", detail)


def check_ports():
    # 后端
    if port_open(BACKEND_PORT):
        status, body = http_get(f"http://127.0.0.1:{BACKEND_PORT}/health")
        if status == 200 and "ok" in body:
            ok(f"后端已在运行 (:{BACKEND_PORT})", "可直接打开前端")
        else:
            warn(f"端口 {BACKEND_PORT} 被占用，但不是本项目",
                 f"health 返回 {status}",
                 "关掉占用它的程序，或换端口启动")
    else:
        ok(f"后端端口空闲 (:{BACKEND_PORT})", "可以启动")

    # 前端
    if port_open(FRONTEND_PORT):
        status, body = http_get(f"http://127.0.0.1:{FRONTEND_PORT}/index.html")
        if status == 200:
            ok(f"前端已在运行 (:{FRONTEND_PORT})",
               f"http://127.0.0.1:{FRONTEND_PORT}/index.html")
        else:
            warn(f"端口 {FRONTEND_PORT} 被占用，但不是本项目",
                 f"index.html 返回 {status}",
                 "关掉占用它的程序，或换端口启动")
    else:
        ok(f"前端端口空闲 (:{FRONTEND_PORT})", "可以启动")


def check_optional():
    if os.environ.get("JINA_API_KEY", "").strip():
        ok("JINA_API_KEY", "已配置，正文抽取多一级后端")
    else:
        warn("JINA_API_KEY 没配置", "可选功能",
             "不配也能用（抓不到的页面可手动粘贴）；需要时去 jina.ai 申请")

    if shutil.which("node"):
        ok("Node.js", "前端语法检查可用")
    else:
        warn("没装 Node.js", "可选",
             "只影响 node --check 前端语法，不影响运行")


# ---------------------------------------------------------------- 主流程

def main():
    check_python()
    check_venv()
    check_dependencies()
    check_data_dir()
    ollama_up = check_ollama_service()
    check_models(ollama_up)
    check_sources_config()
    check_database()
    check_sqlite_caps()
    check_security_config()
    check_ports()
    check_optional()

    label = {"ok": "通过", "warn": "警告", "fail": "失败"}

    print("=" * 60)
    print("MyKnowledgeAI 环境体检")
    print("=" * 60)
    for level, name, detail, fix in results:
        line = f"[{label[level]}] {name}"
        if detail:
            line += f" — {detail}"
        print(line)
        if fix:
            print(f"       修复: {fix}")

    fails = sum(1 for r in results if r[0] == "fail")
    warns = sum(1 for r in results if r[0] == "warn")
    passes = sum(1 for r in results if r[0] == "ok")

    print("-" * 60)
    print(f"通过 {passes} / 警告 {warns} / 失败 {fails}")
    if fails:
        print("结论: 有失败项，先按上面的「修复」逐个解决。")
    elif warns:
        print("结论: 可以运行，警告项可按需处理。")
    else:
        print("结论: 环境完全正常。")

    if not port_open(BACKEND_PORT):
        print()
        print("启动方式: 双击桌面上的 MyKnowledgeAI，或项目根目录的 桌面启动.bat")

    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
