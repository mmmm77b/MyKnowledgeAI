"""环境体检脚本（scripts/doctor.py）扩展检查的离线测试。"""

import importlib.util
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_doctor():
    path = ROOT / "scripts" / "doctor.py"
    spec = importlib.util.spec_from_file_location("doctor_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find(mod, name_part):
    return [r for r in mod.results if name_part in r[1]]


def _make_db(path, schema_version=32, tables=("documents", "chunks", "items",
                                              "sources", "scheduler_state")):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, "
            "applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        for version in range(1, schema_version + 1):
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                (version, f"m{version}"),
            )
        for table in tables:
            conn.execute(f"CREATE TABLE {table} (id INTEGER)")
        conn.commit()
    finally:
        conn.close()


def test_data_dir_prefers_env_and_is_writable(tmp_path, monkeypatch):
    mod = _load_doctor()
    custom = tmp_path / "custom_data"
    monkeypatch.setenv("MKAI_DATA_DIR", str(custom))
    mod.results.clear()
    mod.check_data_dir()
    assert custom.is_dir()
    assert mod.results[0][0] == "ok"
    assert mod.results[0][1] == "数据目录"
    assert "MKAI_DATA_DIR" in mod.results[0][2]

    # 未设 MKAI_DATA_DIR 时回退项目下 data/
    monkeypatch.delenv("MKAI_DATA_DIR", raising=False)
    monkeypatch.setattr(mod, "ROOT", tmp_path / "proj")
    mod.results.clear()
    mod.check_data_dir()
    assert (tmp_path / "proj" / "data").is_dir()
    assert mod.results[0][0] == "ok"


def test_data_dir_fails_when_path_is_file(tmp_path, monkeypatch):
    mod = _load_doctor()
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("MKAI_DATA_DIR", str(blocker))
    mod.results.clear()
    mod.check_data_dir()
    assert len(mod.results) == 1
    assert mod.results[0][0] == "fail"
    assert "不可写" in mod.results[0][1]


def test_database_schema_version_ok_and_lagging(tmp_path, monkeypatch):
    mod = _load_doctor()
    monkeypatch.setenv("MKAI_DATA_DIR", str(tmp_path))
    db = tmp_path / "knowledge.db"
    _make_db(db, schema_version=32)
    mod.results.clear()
    mod.check_database()
    ok_rows = [r for r in mod.results if r[0] == "ok" and r[1] == "数据库"]
    assert ok_rows and "schema v32" in ok_rows[0][2]
    assert not _find(mod, "落后")

    # 删掉最新版本模拟待迁移旧库
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM schema_migrations WHERE version = 32")
    conn.commit()
    conn.close()
    mod.results.clear()
    mod.check_database()
    lag = _find(mod, "schema 版本落后")
    assert lag and lag[0][0] == "warn"
    assert "v31" in lag[0][2] and "v32" in lag[0][2]
    assert "MKAI_DATA_DIR" not in lag[0][2]


def test_database_missing_is_warn(tmp_path, monkeypatch):
    mod = _load_doctor()
    monkeypatch.setenv("MKAI_DATA_DIR", str(tmp_path))
    mod.results.clear()
    mod.check_database()
    assert mod.results[0][0] == "warn"
    assert "不存在" in mod.results[0][1]


def test_sqlite_caps_reports_available_and_missing(monkeypatch):
    mod = _load_doctor()
    mod.results.clear()
    mod.check_sqlite_caps()
    names = [r[1] for r in mod.results]
    assert any("FTS5" in n for n in names)
    assert any("sqlite-vec" in n for n in names)
    assert all(r[0] in ("ok", "warn") for r in mod.results)

    monkeypatch.setattr(mod, "_sqlite_caps", lambda: (False, False))
    mod.results.clear()
    mod.check_sqlite_caps()
    assert [r[0] for r in mod.results] == ["warn", "warn"]
    assert any("FTS5" in r[1] for r in mod.results)
    assert any("sqlite-vec" in r[1] for r in mod.results)


def test_security_config_auth_and_smtp(tmp_path, monkeypatch):
    mod = _load_doctor()
    monkeypatch.setenv("MKAI_DATA_DIR", str(tmp_path))
    for key in ("MKAI_AUTH", "MKAI_AUTH_SECRET", "MKAI_SMTP_HOST",
                "MKAI_SMTP_TO", "MKAI_SMTP_USER", "MKAI_SMTP_PASSWORD",
                "MKAI_SMTP_PORT"):
        monkeypatch.delenv(key, raising=False)

    mod.results.clear()
    mod.check_security_config()
    assert any(r[0] == "warn" and "未开启鉴权" in r[1] for r in mod.results)
    assert any(r[0] == "warn" and "SMTP 邮件推送未配置" in r[1] for r in mod.results)

    # 开鉴权 + 显式密钥
    monkeypatch.setenv("MKAI_AUTH", "1")
    monkeypatch.setenv("MKAI_AUTH_SECRET", "s" * 32)
    mod.results.clear()
    mod.check_security_config()
    assert any(r[0] == "ok" and r[1] == "鉴权已开启" for r in mod.results)

    # 开鉴权但无密钥且无 .auth_secret 文件 → warn
    monkeypatch.delenv("MKAI_AUTH_SECRET")
    mod.results.clear()
    mod.check_security_config()
    assert any(r[0] == "warn" and "密钥未显式设置" in r[1] for r in mod.results)

    # 只有 .auth_secret 文件 → ok
    (tmp_path / ".auth_secret").write_bytes(b"k" * 64)
    mod.results.clear()
    mod.check_security_config()
    assert any(r[0] == "ok" and ".auth_secret" in r[2] for r in mod.results)

    # SMTP 不完整
    monkeypatch.setenv("MKAI_SMTP_HOST", "smtp.example.com")
    mod.results.clear()
    mod.check_security_config()
    assert any(r[0] == "warn" and "配置不完整" in r[1] for r in mod.results)

    # SMTP 完整：只显示主机端口与收件人数，绝不回显密码
    monkeypatch.setenv("MKAI_SMTP_TO", "a@example.com,b@example.com")
    monkeypatch.setenv("MKAI_SMTP_PORT", "465")
    monkeypatch.setenv("MKAI_SMTP_USER", "u@example.com")
    monkeypatch.setenv("MKAI_SMTP_PASSWORD", "secret-auth-code-xyz")
    mod.results.clear()
    mod.check_security_config()
    smtp_ok = [r for r in mod.results if r[0] == "ok" and r[1] == "SMTP 邮件推送"]
    assert smtp_ok
    assert "smtp.example.com:465" in smtp_ok[0][2]
    assert "收件人 2 个" in smtp_ok[0][2]
    assert "secret-auth-code-xyz" not in smtp_ok[0][2]

    # 有用户名无密码 → warn（且不回显）
    monkeypatch.delenv("MKAI_SMTP_PASSWORD")
    mod.results.clear()
    mod.check_security_config()
    warn_rows = [r for r in mod.results if "缺密码" in r[1]]
    assert warn_rows and warn_rows[0][0] == "warn"


def _stub_checks(mod, monkeypatch, failing=None):
    noops = (
        "check_python", "check_venv", "check_dependencies", "check_data_dir",
        "check_models", "check_sources_config", "check_database",
        "check_sqlite_caps", "check_security_config", "check_ports",
        "check_optional",
    )
    for name in noops:
        if name == failing:
            continue
        monkeypatch.setattr(mod, name, lambda *a, **k: None)
    monkeypatch.setattr(mod, "check_ollama_service", lambda: False)
    monkeypatch.setattr(mod, "port_open", lambda *a, **k: True)


def test_main_exit_codes_and_summary(monkeypatch, capsys):
    mod = _load_doctor()
    _stub_checks(mod, monkeypatch)
    mod.results.clear()
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "结论: 环境完全正常。" in out

    mod2 = _load_doctor()
    _stub_checks(mod2, monkeypatch, failing="check_python")
    monkeypatch.setattr(mod2, "check_python",
                        lambda: mod2.fail("测试失败项", "detail", "fix"))
    mod2.results.clear()
    assert mod2.main() == 1
    out = capsys.readouterr().out
    assert "失败 1" in out and "结论: 有失败项" in out
