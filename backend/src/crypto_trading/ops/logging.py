"""Log JSON có cấu trúc + che bí mật (SEC-03, một phần OPS-06; case 0-C11).

Nguồn: gold_trading@72b7dd2 ``ops/logging.py`` (``redact``, ``register_secret``, ``JsonFormatter``,
``configure_logging``). Khác bot vàng:

- Bỏ mẫu của Keycloak / OIDC / token Gateway MT5 (không còn dùng). Bỏ ``code``/``state`` khỏi danh
  sách tên tham số (ở đây ``state=ACTIVE`` là trạng thái Safety, không phải bí mật OIDC).
- Thêm mẫu Binance: header ``X-MBX-APIKEY``, tham số ``signature`` / ``apiKey`` / ``listenKey`` /
  ``secret``, listenKey trong đường dẫn WebSocket, cookie phiên ``__Host-ct_session``, băm mật
  khẩu (``scrypt:…``).
- Che cả các trường ``extra`` của bản ghi log, không chỉ ``msg``.

``register_secret()``: bí mật đã biết giá trị (khóa API, mật khẩu băm, listenKey) bị che ở **mọi
chỗ** xuất hiện, kể cả khi không đứng sau tên tham số nào.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import threading
from datetime import UTC, datetime

correlation_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "correlation_id", default=None
)

_SECRET_KEYS = (
    "password|passwd|pwd|password_hash|secret|api_secret|secret_key|token|refresh_token|"
    "access_token|authorization|cookie|session|"
    # Binance
    "apikey|api_key|api-key|x-mbx-apikey|signature|listenkey|listen_key"
)
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+"), r"\1 ***"),
    (re.compile(r"(__Host-ct_session|__Host-ct_csrf)=[^;\s\"',]+"), r"\1=***"),
    # Header dạng "X-MBX-APIKEY: abc" (không có dấu "=").
    (re.compile(r"(?i)\b(x-mbx-apikey)\s*:\s*[\"']?[A-Za-z0-9]+[\"']?"), r"\1: ***"),
    # Tham số dạng key=value (query string, form, chuỗi tự do).
    (re.compile(rf"(?i)\b({_SECRET_KEYS})=([^&\s\"',;]+)"), r"\1=***"),
    # Dạng JSON / dict: "apiKey": "abc" hoặc 'secret': 'abc'.
    (re.compile(rf"(?i)([\"']?(?:{_SECRET_KEYS})[\"']?\s*[:=]\s*)[\"'][^\"']*[\"']"),
     r"\1'***'"),
    # listenKey nằm trong đường dẫn WebSocket User Data Stream: .../ws/<listenKey>.
    (re.compile(r"(wss?://[^\s/]+(?:/[A-Za-z0-9_-]+)*/ws/)[A-Za-z0-9]{20,}"), r"\1***"),
    # Mật khẩu trong URL database.
    (re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?://[^:/\s@]+:)[^@\s]+@"), r"\1***@"),
    # Chuỗi băm mật khẩu scrypt (SEC-01) đứng một mình.
    (re.compile(r"\bscrypt:[A-Za-z0-9:=+/._-]+"), "scrypt:***"),
]

_KNOWN_SECRETS: set[str] = set()
_KNOWN_LOCK = threading.Lock()
_MIN_KNOWN_LEN = 8  # giá trị quá ngắn dễ trùng chữ thường → từ chối đăng ký


def register_secret(value: str) -> None:
    """Đăng ký giá trị bí mật để che ở mọi chỗ trong log."""
    if not isinstance(value, str) or len(value) < _MIN_KNOWN_LEN:
        raise ValueError("bí mật quá ngắn để che an toàn")
    with _KNOWN_LOCK:
        _KNOWN_SECRETS.add(value)


def _clear_registered_secrets_for_tests() -> None:
    with _KNOWN_LOCK:
        _KNOWN_SECRETS.clear()


def redact(text: str) -> str:
    with _KNOWN_LOCK:
        known = sorted(_KNOWN_SECRETS, key=len, reverse=True)
    for secret in known:
        if secret in text:
            text = text.replace(secret, "***")
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


# Thuộc tính chuẩn của LogRecord — mọi thuộc tính khác là "extra" do code tự thêm.
_STD_ATTRS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {
    "message", "asctime", "taskName",
}


def _safe_extra(value: object) -> object:
    if isinstance(value, bool | int | float) or value is None:
        return value
    return redact(str(value))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        try:
            msg = record.getMessage()
        except Exception:  # args không khớp format: vẫn ghi được, không làm sập
            msg = str(record.msg)
        out: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(msg),
            "correlation_id": getattr(record, "correlation_id", None) or correlation_id.get(),
        }
        for key, value in vars(record).items():
            if key not in _STD_ATTRS and key != "correlation_id" and key not in out:
                out[redact(str(key))] = _safe_extra(value)
        if record.exc_info:
            out["exc"] = redact(self.formatException(record.exc_info))
        if record.stack_info:
            out["stack"] = redact(self.formatStack(record.stack_info))
        return json.dumps(out, ensure_ascii=False)


def configure_logging(level: str = "INFO", stream=None) -> logging.Handler:
    """Một handler JSON duy nhất ở root; mọi logger (kể cả thư viện) đi qua bộ che.

    ``logging.raiseExceptions = False``: mặc định, khi một handler lỗi, Python in **message và
    args gốc** ra stderr (``Handler.handleError``) — đi vòng qua bộ che → tắt (soát SEC-03).
    """
    logging.raiseExceptions = False
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    # httpx ghi INFO cả URL có query (``signature=``...): bộ che đã che, nhưng không cần ghi —
    # ``binance_gateway`` tự log path + mã trạng thái (không query). Lớp bảo vệ thứ hai.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    # Access log của uvicorn ghi cả query string → tắt hẳn (``--no-access-log`` bị vô hiệu vì
    # dòng ``propagate = True`` ở trên chạy SAU uvicorn — gặp khi dựng Docker thật). OPS-06 thay
    # bằng log truy cập riêng không ghi query.
    logging.getLogger("uvicorn.access").setLevel(logging.CRITICAL + 1)
    return handler
