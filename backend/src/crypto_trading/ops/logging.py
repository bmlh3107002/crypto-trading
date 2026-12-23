"""Log JSON có cấu trúc + che bí mật + correlation id (SEC-03, OPS-06; case 0-C11).

Nguồn: gold_trading@72b7dd2 ``ops/logging.py`` (``redact``, ``register_secret``, ``JsonFormatter``,
``configure_logging``). Khác bot vàng:

- Bỏ mẫu của Keycloak / OIDC / token Gateway MT5 (không còn dùng). Bỏ ``code``/``state`` khỏi danh
  sách tên tham số (ở đây ``state=ACTIVE`` là trạng thái Safety, không phải bí mật OIDC).
- Thêm mẫu Binance: header ``X-MBX-APIKEY``, tham số ``signature`` / ``apiKey`` / ``listenKey`` /
  ``secret``, listenKey trong đường dẫn WebSocket, cookie phiên ``__Host-ct_session``, băm mật
  khẩu (``scrypt:…``).
- Che cả các trường ``extra`` của bản ghi log, không chỉ ``msg``.

``CorrelationMiddleware`` (OPS-06): mỗi request một ``correlation_id`` (lấy ``X-Request-ID`` do
nginx đặt nếu hợp lệ, không thì tự sinh), gắn vào mọi dòng log trong request và trả lại ở header;
ghi log truy cập riêng **chỉ có method + path + mã + thời gian** — không query, không header.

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
import time
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from datetime import UTC, datetime
from typing import Any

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
    # Token bot Telegram: nằm trong đường dẫn URL, không đứng sau tên tham số nào.
    (re.compile(r"(?<!\d)\d{6,12}(?::|%3[Aa])[A-Za-z0-9_-]{30,}"), "***"),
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


def _thread_error(args: threading.ExceptHookArgs) -> None:
    """Lỗi thoát ra khỏi một luồng: mặc định Python in thẳng thông điệp gốc ra stderr, đi vòng qua
    bộ che (thử 2026-12-23: URL kèm token lộ nguyên). Ghi qua log để được che."""
    if args.exc_type is SystemExit:
        return
    logging.getLogger("crypto_trading.thread").critical(
        "luồng nền chết", extra={"thread_name": args.thread.name if args.thread else None},
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def configure_logging(level: str = "INFO", stream=None) -> logging.Handler:
    """Một handler JSON duy nhất ở root; mọi logger (kể cả thư viện) đi qua bộ che.

    ``logging.raiseExceptions = False``: mặc định, khi một handler lỗi, Python in **message và
    args gốc** ra stderr (``Handler.handleError``) — đi vòng qua bộ che → tắt (soát SEC-03).
    """
    logging.raiseExceptions = False
    threading.excepthook = _thread_error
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
    # dòng ``propagate = True`` ở trên chạy SAU uvicorn — gặp khi dựng Docker thật). Thay bằng
    # ``CorrelationMiddleware`` (không ghi query).
    logging.getLogger("uvicorn.access").setLevel(logging.CRITICAL + 1)
    return handler


# --- correlation id + log truy cập (OPS-06) ------------------------------------------------------

#: ``X-Request-ID`` nhận từ ngoài chỉ dùng khi đúng dạng này (nginx ``$request_id`` = 32 hex).
#: Giá trị lạ (dài, có xuống dòng, ký tự điều khiển) → tự sinh, không ghi giá trị lạ vào log.
_RID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
#: Đường dẫn dài hơn thế bị cắt trong log (chống làm ngập log).
MAX_LOGGED_PATH = 256
#: Healthcheck Docker gọi 10 s/lần: không ghi để khỏi ngập log.
_QUIET_PATHS = frozenset({"/api/health"})
access_log = logging.getLogger("crypto_trading.access")

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


def _request_id(scope: Scope) -> str:
    for k, v in scope.get("headers", []):
        if k == b"x-request-id":
            given = v.decode("latin-1")
            return given if _RID.match(given) else uuid.uuid4().hex
    return uuid.uuid4().hex


class CorrelationMiddleware:
    """ASGI: gắn correlation id cho request + ghi log truy cập không có query string.

    Nguồn: gold_trading@72b7dd2 ``ops/logging.py`` (``CorrelationMiddleware``). Khác: cắt đường
    dẫn dài; header ``X-Request-ID`` cũ từ app (nếu có) bị thay, không trùng hai header.
    """

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = _request_id(scope)
        token = correlation_id.set(rid)
        started = time.perf_counter()
        status = {"code": 500}  # app ném lỗi trước khi trả lời → ghi 500

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() != b"x-request-id"]
                message["headers"] = [*headers, (b"x-request-id", rid.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = str(scope.get("path", ""))
            if path not in _QUIET_PATHS:
                if len(path) > MAX_LOGGED_PATH:
                    path = path[:MAX_LOGGED_PATH] + "…"
                method = str(scope.get("method", ""))
                access_log.info(
                    "%s %s %s", method, path, status["code"],
                    extra={"method": method, "path": path, "status": status["code"],
                           "duration_ms": round((time.perf_counter() - started) * 1000, 1)},
                )
            correlation_id.reset(token)
