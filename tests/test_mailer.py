"""通知邮件推送通道（SMTP 可选配置）离线测试：全部 monkeypatch smtplib，不碰网络。"""

import json
import smtplib
import socket
import ssl
import threading
import time

import pytest
from fastapi.testclient import TestClient

from backend import mailer
from backend.main import app

SMTP_ENV_KEYS = (
    "MKAI_SMTP_HOST",
    "MKAI_SMTP_PORT",
    "MKAI_SMTP_USER",
    "MKAI_SMTP_PASSWORD",
    "MKAI_SMTP_FROM",
    "MKAI_SMTP_TO",
    "MKAI_SMTP_SSL",
    "MKAI_SMTP_TLS",
    "MKAI_SMTP_VERIFY_TLS",
    "MKAI_SMTP_TIMEOUT",
)


@pytest.fixture(autouse=True)
def _clean_smtp_env(monkeypatch, tmp_path):
    for key in SMTP_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(mailer, "STATE_DIR", tmp_path)
    yield


class FakeServer:
    def __init__(self, log, exc_on=None, done=None):
        self.log = log
        self.exc_on = exc_on
        self.done = done
        self.login_args = None
        self.starttls_called = False
        self.starttls_context = None
        self.message = None
        self.send_kwargs = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        self.log.append(("ehlo",))

    def starttls(self, context=None):
        if self.exc_on == "starttls":
            raise RuntimeError("tls failed")
        self.starttls_called = True
        self.starttls_context = context
        self.log.append(("starttls",))

    def login(self, user, password):
        if self.exc_on == "login":
            raise RuntimeError("auth failed")
        self.login_args = (user, password)
        self.log.append(("login", user))

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if self.exc_on == "send":
            raise RuntimeError("send failed")
        self.message = msg
        self.send_kwargs = {"from_addr": from_addr, "to_addrs": to_addrs}
        self.log.append(("send", list(to_addrs or [])))
        if self.done is not None:
            self.done.set()

    def quit(self):
        self.log.append(("quit",))


def _configure(monkeypatch, **overrides):
    env = {
        "MKAI_SMTP_HOST": "smtp.example.com",
        "MKAI_SMTP_PORT": "465",
        "MKAI_SMTP_USER": "bot@example.com",
        "MKAI_SMTP_PASSWORD": "super-secret-pass",
        "MKAI_SMTP_TO": "a@example.com, b@example.com",
    }
    env.update(overrides)
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)


def test_disabled_when_not_configured(monkeypatch):
    assert mailer.config() is None
    assert mailer.enabled() is False
    assert mailer.notify("测试通知") is False
    st = mailer.public_status()
    assert st["enabled"] is False
    assert st["to"] == []
    assert st["has_password"] is False


def test_config_defaults_and_overrides(monkeypatch):
    monkeypatch.setenv("MKAI_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("MKAI_SMTP_TO", "a@example.com, b@example.com")
    cfg = mailer.config()
    assert cfg["port"] == 465
    assert cfg["ssl"] is True
    assert cfg["tls"] is False
    assert cfg["from_addr"] == "a@example.com"
    assert cfg["timeout"] == 10.0

    monkeypatch.setenv("MKAI_SMTP_PORT", "587")
    monkeypatch.setenv("MKAI_SMTP_USER", "bot@example.com")
    cfg = mailer.config()
    assert cfg["port"] == 587
    assert cfg["ssl"] is False
    assert cfg["tls"] is True
    assert cfg["from_addr"] == "bot@example.com"

    monkeypatch.setenv("MKAI_SMTP_PORT", "not-a-port")
    monkeypatch.setenv("MKAI_SMTP_TLS", "0")
    monkeypatch.setenv("MKAI_SMTP_TIMEOUT", "-3")
    cfg = mailer.config()
    assert cfg["port"] == 465
    assert cfg["ssl"] is True
    assert cfg["tls"] is False
    assert cfg["timeout"] == 10.0


def test_send_email_ssl_with_login(monkeypatch):
    calls = []
    log = []

    def fake_ssl(host, port, timeout=None, context=None):
        calls.append(("ssl", host, port, timeout))
        return FakeServer(log)

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", fake_ssl)
    _configure(monkeypatch)
    ok = mailer.send_email("主题", "第一行\n第二行")
    assert ok is True
    assert calls == [("ssl", "smtp.example.com", 465, 10.0)]
    server_log = log
    assert ("login", "bot@example.com") in server_log
    assert server_log[-1] == ("quit",)
    assert ("starttls",) not in server_log


def test_send_email_starttls_without_login(monkeypatch):
    calls = []
    log = []
    created = []

    def fake_smtp(host, port, timeout=None):
        calls.append(("smtp", host, port, timeout))
        srv = FakeServer(log)
        created.append(srv)
        return srv

    monkeypatch.setattr(mailer.smtplib, "SMTP", fake_smtp)
    _configure(monkeypatch, MKAI_SMTP_PORT="587", MKAI_SMTP_USER=None,
               MKAI_SMTP_PASSWORD=None)
    ok = mailer.send_email("标题", "正文内容")
    assert ok is True
    assert calls == [("smtp", "smtp.example.com", 587, 10.0)]
    srv = created[0]
    assert srv.starttls_called is True
    assert srv.login_args is None
    assert srv.send_kwargs == {
        "from_addr": "a@example.com",
        "to_addrs": ["a@example.com", "b@example.com"],
    }
    msg = srv.message
    assert msg["Subject"] == "标题"
    assert msg["From"] == "a@example.com"
    assert msg["To"] == "a@example.com, b@example.com"
    assert "正文内容" in msg.get_content()


def test_send_email_failure_is_quiet_and_hides_password(monkeypatch, caplog):
    monkeypatch.setattr(
        mailer.smtplib,
        "SMTP_SSL",
        lambda host, port, timeout=None, context=None: FakeServer([], exc_on="login"),
    )
    _configure(monkeypatch)
    with caplog.at_level("WARNING"):
        ok = mailer.send_email("主题", "正文")
    assert ok is False
    assert "super-secret-pass" not in caplog.text


def test_notify_subject_and_async_uses_config(monkeypatch):
    done = threading.Event()
    created = []

    def fake_ssl(host, port, timeout=None, context=None):
        srv = FakeServer([], done=done)
        created.append(srv)
        return srv

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", fake_ssl)
    _configure(monkeypatch)
    assert mailer.notify("🤖 定时研究有结果了：RAG 是什么\n第二行内容") is True
    assert done.wait(timeout=5)
    msg = created[0].message
    assert msg["Subject"].startswith("[MyKnowledgeAI] 🤖 定时研究有结果了")
    assert "第二行内容" in msg.get_content()
    deadline = time.time() + 2
    while time.time() < deadline and mailer.last_status()["last_source"] != "notify":
        time.sleep(0.01)
    st = mailer.last_status()
    assert st["last_source"] == "notify"
    assert st["last_attempt_at"] and st["last_error"] == ""


def test_notifications_add_persists_and_pushes_email(test_db, monkeypatch):
    from backend import notifications

    done = threading.Event()
    log = []
    created = []

    def fake_ssl(host, port, timeout=None, context=None):
        srv = FakeServer(log, done=done)
        created.append(srv)
        return srv

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", fake_ssl)
    _configure(monkeypatch)
    nid = notifications.add(0, "学习提醒：2 个主题待复习")
    items = notifications.list_notifications(user_id=0)
    assert any(i["id"] == nid and "学习提醒" in i["text"] for i in items)
    assert done.wait(timeout=5)
    assert created[0].send_kwargs["to_addrs"] == ["a@example.com", "b@example.com"]
    assert "学习提醒：2 个主题待复习" in created[0].message.get_content()


def test_notifications_add_survives_smtp_failure(test_db, monkeypatch):
    from backend import notifications

    def boom(host, port, timeout=None, context=None):
        raise OSError("connection refused")

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", boom)
    _configure(monkeypatch)
    nid = notifications.add(0, "失败也要落库的通知")
    items = notifications.list_notifications(user_id=0)
    assert any(i["id"] == nid and i["text"] == "失败也要落库的通知" for i in items)


def test_settings_email_status_never_returns_password(test_db, monkeypatch):
    _configure(monkeypatch)
    with TestClient(app) as client:
        r = client.get("/settings")
    assert r.status_code == 200
    data = r.json()
    email = data["system"]["email"]
    assert email["enabled"] is True
    assert email["host"] == "smtp.example.com"
    assert email["port"] == 465
    assert email["to"] == ["a@example.com", "b@example.com"]
    assert email["has_password"] is True
    assert "password" not in email
    assert "super-secret-pass" not in json.dumps(data, ensure_ascii=False)
    assert email["last_send"]["last_attempt_at"] == ""
    assert email["last_send"]["last_error"] == ""


def test_send_email_records_sanitized_last_status(monkeypatch):
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL",
                        lambda host, port, timeout=None, context=None: FakeServer([]))
    _configure(monkeypatch)
    assert mailer.send_email("主题", "正文", source="test") is True
    st = mailer.last_status()
    assert st["last_source"] == "test"
    assert st["last_attempt_at"]
    assert st["last_success_at"]
    assert st["last_error"] == ""
    first_success = st["last_success_at"]

    def boom(host, port, timeout=None, context=None):
        raise OSError("auth rejected super-secret-pass")

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", boom)
    assert mailer.send_email("主题", "正文", source="notify") is False
    st2 = mailer.last_status()
    assert st2["last_source"] == "notify"
    assert st2["last_attempt_at"]
    assert st2["last_success_at"] == first_success
    assert "OSError" in st2["last_error"] and "***" in st2["last_error"]
    assert "super-secret-pass" not in st2["last_error"]
    raw = (mailer._state_path()).read_text(encoding="utf-8")
    assert "super-secret-pass" not in raw


def test_settings_email_status_exposes_last_send_without_password(test_db, monkeypatch):
    done = threading.Event()
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL",
                        lambda host, port, timeout=None, context=None: FakeServer([], done=done))
    _configure(monkeypatch)
    with TestClient(app) as client:
        r = client.post("/settings/email/test")
        assert r.status_code == 200
        assert done.wait(timeout=5)
        data = client.get("/settings").json()
    email = data["system"]["email"]
    last = email["last_send"]
    assert last["last_source"] == "test"
    assert last["last_attempt_at"] and last["last_success_at"]
    assert last["last_error"] == ""
    dumped = json.dumps(data, ensure_ascii=False)
    assert "super-secret-pass" not in dumped
    assert "password" not in email


def test_settings_email_test_endpoint_disabled(test_db, monkeypatch):
    with TestClient(app) as client:
        r = client.post("/settings/email/test")
    assert r.status_code == 400
    assert "未配置邮件推送" in r.json()["detail"]
    assert "password" not in r.json()["detail"].lower()


def test_settings_email_test_endpoint_sends(test_db, monkeypatch):
    done = threading.Event()
    created = []

    def fake_ssl(host, port, timeout=None, context=None):
        srv = FakeServer([], done=done)
        created.append(srv)
        return srv

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", fake_ssl)
    _configure(monkeypatch)
    with TestClient(app) as client:
        r = client.post("/settings/email/test")
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["to"] == ["a@example.com", "b@example.com"]
    assert data["host"] == "smtp.example.com"
    assert "super-secret-pass" not in json.dumps(data, ensure_ascii=False)
    assert "password" not in data
    assert done.wait(timeout=5)
    msg = created[0].message
    assert "测试邮件" in msg["Subject"]
    assert "SMTP 配置可用" in msg.get_content()


def test_settings_email_test_endpoint_failure_is_generic(test_db, monkeypatch, caplog):
    def boom(host, port, timeout=None, context=None):
        raise OSError("connection refused")

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", boom)
    _configure(monkeypatch)
    with caplog.at_level("WARNING"):
        with TestClient(app) as client:
            r = client.post("/settings/email/test")
    assert r.status_code == 502
    detail = r.json()["detail"]
    assert "测试邮件发送失败" in detail
    assert "connection refused" not in detail
    assert "super-secret-pass" not in detail
    assert "super-secret-pass" not in caplog.text


def test_config_verify_tls_default_and_override(monkeypatch):
    _configure(monkeypatch)
    cfg = mailer.config()
    assert cfg["verify_tls"] is True
    st = mailer.public_status()
    assert st["verify_tls"] is True
    assert "password" not in st
    assert "super-secret-pass" not in json.dumps(st, ensure_ascii=False)

    _configure(monkeypatch, MKAI_SMTP_VERIFY_TLS="0")
    cfg = mailer.config()
    assert cfg["verify_tls"] is False
    assert mailer.public_status()["verify_tls"] is False


def test_ssl_context_verification_and_starttls_context(monkeypatch):
    seen = {}

    def fake_ssl(host, port, timeout=None, context=None):
        seen["ctx"] = context
        return FakeServer([])

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", fake_ssl)
    _configure(monkeypatch)
    assert mailer.send_email("主题", "正文") is True
    ctx = seen["ctx"]
    assert ctx is not None
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True

    created = []

    def fake_smtp(host, port, timeout=None):
        srv = FakeServer([])
        created.append(srv)
        return srv

    monkeypatch.setattr(mailer.smtplib, "SMTP", fake_smtp)
    _configure(monkeypatch, MKAI_SMTP_PORT="587", MKAI_SMTP_USER=None,
               MKAI_SMTP_PASSWORD=None, MKAI_SMTP_VERIFY_TLS="0")
    assert mailer.send_email("主题", "正文") is True
    ctx2 = created[0].starttls_context
    assert ctx2 is not None
    assert ctx2.verify_mode == ssl.CERT_NONE
    assert ctx2.check_hostname is False


def test_classify_error_codes():
    cases = [
        (smtplib.SMTPAuthenticationError(535, b"bad"), "auth_failed"),
        (ssl.SSLCertVerificationError("bad cert"), "tls_verify_failed"),
        (ssl.SSLError("handshake"), "tls_failed"),
        (smtplib.SMTPRecipientsRefused({}), "recipient_refused"),
        (smtplib.SMTPSenderRefused(550, b"no", "a@example.com"), "sender_refused"),
        (smtplib.SMTPConnectError(421, b"busy"), "connect_failed"),
        (OSError("refused"), "connect_failed"),
        (TimeoutError("slow"), "timeout"),
        (ValueError("weird"), "unknown"),
    ]
    for exc, code in cases:
        got_code, hint = mailer.classify_error(exc)
        assert got_code == code, f"{type(exc).__name__} -> {got_code}"
        assert hint
    code, hint = mailer.classify_error(socket.gaierror("no host"))
    assert code == "host_not_found" and "MKAI_SMTP_HOST" in hint


def test_error_classification_recorded_and_cleared(monkeypatch):
    def auth_boom(host, port, timeout=None, context=None):
        raise smtplib.SMTPAuthenticationError(535, b"bad auth super-secret-pass")

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", auth_boom)
    _configure(monkeypatch)
    assert mailer.send_email("主题", "正文", source="test") is False
    st = mailer.last_status()
    assert st["last_error_code"] == "auth_failed"
    assert "认证失败" in st["last_error_hint"]
    assert "super-secret-pass" not in st["last_error"]
    assert "super-secret-pass" not in st["last_error_hint"]
    raw = mailer._state_path().read_text(encoding="utf-8")
    assert "super-secret-pass" not in raw

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL",
                        lambda host, port, timeout=None, context=None: FakeServer([]))
    assert mailer.send_email("主题", "正文", source="test") is True
    st2 = mailer.last_status()
    assert st2["last_error"] == ""
    assert st2["last_error_code"] == ""
    assert st2["last_error_hint"] == ""


def test_settings_email_exposes_error_hint_without_password(test_db, monkeypatch):
    def cert_boom(host, port, timeout=None, context=None):
        raise ssl.SSLCertVerificationError("cert verify super-secret-pass")

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", cert_boom)
    _configure(monkeypatch)
    with TestClient(app) as client:
        r = client.post("/settings/email/test")
        assert r.status_code == 502
        data = client.get("/settings").json()
    last = data["system"]["email"]["last_send"]
    assert last["last_error_code"] == "tls_verify_failed"
    assert "MKAI_SMTP_VERIFY_TLS" in last["last_error_hint"]
    dumped = json.dumps(data, ensure_ascii=False)
    assert "super-secret-pass" not in dumped
