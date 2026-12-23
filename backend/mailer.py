"""可选邮件推送通道：SMTP 未配置时静默禁用，不阻塞站内通知落库。

配置全部走环境变量（与 MKAI_WEBHOOK_URL 同一风格），设置页只读状态、
不回显密码；密码只从环境变量读，不会写进日志或错误信息。

- MKAI_SMTP_HOST       SMTP 服务器（不填=禁用邮件推送）
- MKAI_SMTP_PORT       端口（默认 465 当 SSL，否则 587）
- MKAI_SMTP_USER       登录用户名（可空=不认证）
- MKAI_SMTP_PASSWORD   登录密码 / 授权码
- MKAI_SMTP_FROM       发件人（默认同 MKAI_SMTP_USER）
- MKAI_SMTP_TO         收件人，逗号分隔
- MKAI_SMTP_SSL        "1"=隐式 SSL（465 常用），"0"=不用 SSL；默认看端口是否为 465
- MKAI_SMTP_TLS        "1"=STARTTLS（587 常用），"0"=关；默认非 SSL 时开
- MKAI_SMTP_TIMEOUT    连接超时秒数（默认 10）
"""

import json
import os
import smtplib
import threading
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from backend import database
from backend.logging_utils import get_logger

log = get_logger("mailer")

EMAIL_STATE_NAME = "email_state.json"
STATE_DIR = database.DATA_DIR
_STATE_LOCK = threading.Lock()


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _state_path(state_dir=None):
    return (state_dir or STATE_DIR) / EMAIL_STATE_NAME


def load_last_status(state_dir=None):
    """读取最近一次 SMTP 发信状态（文件损坏/不存在按空状态）。"""
    try:
        data = json.loads(_state_path(state_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_last_status(state, state_dir=None):
    path = _state_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state or {}, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def last_status():
    """给设置页/接口看的最近一次发信状态：绝不含密码等敏感配置。"""
    st = load_last_status()
    return {
        "last_attempt_at": st.get("last_attempt_at") or "",
        "last_success_at": st.get("last_success_at") or "",
        "last_error": st.get("last_error") or "",
        "last_source": st.get("last_source") or "",
    }


def _sanitize_error(exc, password=""):
    text = f"{type(exc).__name__}: {exc}"
    if password:
        text = text.replace(str(password), "***")
    return text[:300]


def _record_result(ok, source="", error="", state_dir=None):
    """记录最近一次发信结果（旁路状态，失败不影响发信本身）。"""
    try:
        with _STATE_LOCK:
            st = load_last_status(state_dir)
            now = _now_iso()
            st["last_attempt_at"] = now
            st["last_source"] = str(source or "")[:20]
            if ok:
                st["last_success_at"] = now
                st["last_error"] = ""
            else:
                st["last_error"] = str(error or "")[:300]
            _save_last_status(st, state_dir)
    except Exception as exc:
        log.warning("SMTP 发信状态写入失败（忽略）：%s", type(exc).__name__)


def _env_bool(name, default):
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() not in ("0", "false", "no", "off")


def _masked_port(raw):
    try:
        port = int(str(raw).strip())
    except (TypeError, ValueError):
        return 0
    if 1 <= port <= 65535:
        return port
    return 0


def _timeout(raw):
    try:
        v = float(str(raw).strip())
    except (TypeError, ValueError):
        return 10.0
    return v if v > 0 else 10.0


def config():
    """读 SMTP 配置；未配置 host 或 to 返回 None（=静默禁用）。"""
    host = (os.environ.get("MKAI_SMTP_HOST") or "").strip()
    to = [x.strip() for x in (os.environ.get("MKAI_SMTP_TO") or "").split(",") if x.strip()]
    if not host or not to:
        return None
    port_env = _masked_port(os.environ.get("MKAI_SMTP_PORT", ""))
    if port_env:
        port = port_env
        ssl = _env_bool("MKAI_SMTP_SSL", port == 465)
    else:
        ssl = _env_bool("MKAI_SMTP_SSL", True)
        port = 465 if ssl else 587
    tls = _env_bool("MKAI_SMTP_TLS", not ssl)
    user = (os.environ.get("MKAI_SMTP_USER") or "").strip()
    password = os.environ.get("MKAI_SMTP_PASSWORD") or ""
    from_addr = (os.environ.get("MKAI_SMTP_FROM") or "").strip() or user or to[0]
    return {
        "host": host,
        "port": port,
        "ssl": ssl,
        "tls": bool(tls and not ssl),
        "user": user,
        "password": password,
        "from_addr": from_addr,
        "to": to,
        "timeout": _timeout(os.environ.get("MKAI_SMTP_TIMEOUT", "")),
    }


def enabled():
    return config() is not None


def public_status():
    """给设置页/接口看的配置状态：绝不包含密码原文。"""
    cfg = config()
    last = last_status()
    if not cfg:
        return {
            "enabled": False,
            "host": "",
            "port": 0,
            "ssl": False,
            "tls": False,
            "user": "",
            "from": "",
            "to": [],
            "has_password": False,
            "last_send": last,
        }
    return {
        "enabled": True,
        "host": cfg["host"],
        "port": cfg["port"],
        "ssl": cfg["ssl"],
        "tls": cfg["tls"],
        "user": cfg["user"],
        "from": cfg["from_addr"],
        "to": list(cfg["to"]),
        "has_password": bool(cfg["password"]),
        "last_send": last,
    }


def _subject_for(text):
    first = (str(text or "").strip().splitlines() or [""])[0].strip()
    if not first:
        first = "通知"
    if len(first) > 80:
        first = first[:80] + "…"
    return f"[MyKnowledgeAI] {first}"


def send_email(subject, body, cfg=None, source="smtp", state_dir=None):
    """同步发送一封邮件；失败只记日志（不抛错，不影响站内通知）。"""
    cfg = cfg or config()
    if not cfg:
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from_addr"]
    msg["To"] = ", ".join(cfg["to"])
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(str(body or ""), charset="utf-8")
    server = None
    try:
        if cfg["ssl"]:
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=cfg["timeout"])
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=cfg["timeout"])
        try:
            if cfg["tls"]:
                server.starttls()
            if cfg["user"]:
                server.login(cfg["user"], cfg["password"])
            server.send_message(msg, from_addr=cfg["from_addr"], to_addrs=list(cfg["to"]))
        finally:
            try:
                server.quit()
            except Exception:
                pass
        _record_result(True, source, state_dir=state_dir)
        return True
    except Exception as exc:
        # 不带出 password：日志与状态里的错误文本都先做脱敏
        safe_error = _sanitize_error(exc, cfg.get("password") or "")
        _record_result(False, source, safe_error, state_dir=state_dir)
        log.warning("SMTP 发送失败（站内通知已保存）：%s", safe_error)
        return False


def _send_in_thread(subject, body, cfg, state_dir=None):
    send_email(subject, body, cfg=cfg, source="notify", state_dir=state_dir)


def notify(text):
    """把一条通知内容通过邮件推给 MKAI_SMTP_TO（后台线程；未配置直接跳过）。"""
    cfg = config()
    if not cfg:
        return False
    subject = _subject_for(text)
    try:
        state_dir = STATE_DIR
        t = threading.Thread(
            target=_send_in_thread,
            args=(subject, str(text or ""), cfg, state_dir),
            name="mkai-smtp",
            daemon=True,
        )
        t.start()
        return True
    except Exception as exc:
        log.warning("SMTP 推送线程启动失败（站内通知已保存）：%s: %s", type(exc).__name__, exc)
        return False
