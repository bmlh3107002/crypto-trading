"""SEC-03: bí mật không bao giờ lọt vào log (case 0-C11), ``Secret`` không tự lộ."""

from __future__ import annotations

import copy
import io
import json
import logging
import pickle
import secrets
import string

import pytest

from crypto_trading.common.secrets import Secret, error_code_for_exception, error_code_for_http
from crypto_trading.ops.logging import (
    JsonFormatter,
    _clear_registered_secrets_for_tests,
    configure_logging,
    redact,
    register_secret,
)

ALNUM = string.ascii_letters + string.digits


def fake_key(n: int = 64) -> str:
    return "".join(secrets.choice(ALNUM) for _ in range(n))


@pytest.fixture(autouse=True)
def _clean():
    _clear_registered_secrets_for_tests()
    yield
    _clear_registered_secrets_for_tests()


@pytest.fixture
def capture():
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    yield buf
    logging.getLogger().handlers.clear()


# --- redact theo mẫu ----------------------------------------------------------------------


@pytest.mark.parametrize("text,leak", [
    ("GET /fapi/v1/order?symbol=BTCUSDT&timestamp=1&signature=abcdef0123456789", "abcdef0123"),
    ("X-MBX-APIKEY: AbCdEf0123456789xyz", "AbCdEf0123"),
    ("x-mbx-apikey:AbCdEf0123456789xyz", "AbCdEf0123"),
    ("{'X-MBX-APIKEY': 'AbCdEf0123456789xyz'}", "AbCdEf0123"),
    ('{"apiKey": "AbCdEf0123456789xyz", "x": 1}', "AbCdEf0123"),
    ("listenKey=pqrsTUVW0123456789abcdefgh", "pqrsTUVW01"),
    ('{"listenKey":"pqrsTUVW0123456789abcdefgh"}', "pqrsTUVW01"),
    ("wss://fstream.binance.com/ws/pqrsTUVW0123456789abcdefghij", "pqrsTUVW01"),
    ("wss://demo-fstream.binance.com/private/ws/pqrsTUVW0123456789abcdefghij", "pqrsTUVW01"),
    ("secret=s3cr3tValue99", "s3cr3tValue"),
    ("api_secret='s3cr3tValue99'", "s3cr3tValue"),
    ("password=hunter2hunter2", "hunter2"),
    ("password_hash=scrypt$16384$8$1$c2FsdA==$aGFzaA==", "aGFzaA"),
    ("loaded scrypt$16384$8$1$c2FsdA==$aGFzaA== from env", "aGFzaA"),
    ("Cookie: __Host-ct_session=sess1234567890abc; other=1", "sess1234567890"),
    ("Authorization: Bearer eyJabc.def.ghi", "eyJabc"),
    ("postgresql+psycopg://ct:dbPassw0rd@db:5432/ct", "dbPassw0rd"),
])
def test_patterns_redacted(text, leak):
    out = redact(text)
    assert leak not in out and "***" in out


@pytest.mark.parametrize("text", [
    "Safety state=ACTIVE reason_code=USER_RESUME",
    "symbol=BTCUSDT interval=1h limit=500",
    "sha256 3f2a9b0c1d2e3f405162738495a6b7c8d9e0f1a2b3c4d5e6f708192a3b4c5d6e",
    "wss://fstream.binance.com/ws/btcusdt@kline_1h",
])
def test_non_secrets_kept(text):
    # Không che nhầm thứ cần để gỡ lỗi (trạng thái, tham số thị trường, checksum, tên stream).
    assert redact(text) == text


def test_registered_value_redacted_anywhere():
    k = fake_key()
    register_secret(k)
    assert k not in redact(f"weird{k}place and again {k}")
    assert redact("x") == "x"


@pytest.mark.parametrize("bad", ["", "short", None, 12345678])
def test_register_rejects_short_or_non_str(bad):
    with pytest.raises(ValueError):
        register_secret(bad)


# --- Secret -------------------------------------------------------------------------------


def test_secret_never_prints_value():
    v = fake_key()
    s = Secret("binance_api_key", v)
    for shown in (repr(s), str(s), f"{s}", f"{s!r}", f"{s:>80}", "%s" % s, "{}".format(s),  # noqa: UP031, UP032 — cố ý thử mọi cách in
                  str([s]), str({"k": s})):
        assert v not in shown
    assert s.reveal() == v


def test_secret_not_serializable_but_comparable():
    s = Secret("k", fake_key())
    with pytest.raises(TypeError):
        pickle.dumps(s)
    with pytest.raises(TypeError):
        json.dumps(s)
    assert s == Secret("k", s.reveal()) and hash(s) == hash(Secret("k", s.reveal()))
    with pytest.raises(TypeError):
        copy.deepcopy(s)  # deepcopy dùng __reduce__ → cũng bị chặn (không nhân bản bí mật)


def test_secret_registers_with_redactor():
    v = fake_key()
    Secret("k", v)
    assert v not in redact(f"value is {v}")


def test_secret_rejects_empty():
    with pytest.raises(ValueError):
        Secret("k", "")


# --- toàn luồng log -----------------------------------------------------------------------


def test_no_secret_in_logs_after_full_flow(capture):
    key, sec, lk = fake_key(), fake_key(), fake_key(60)
    creds = (Secret("binance_api_key", key), Secret("binance_api_secret", sec))
    register_secret(lk)
    log = logging.getLogger("crypto_trading.test")
    log.info("dùng khóa %s / %r", creds[0], creds[1])
    log.info("gửi %s", f"https://fapi.binance.com/fapi/v1/account?timestamp=1&signature={sec}")
    log.info("header %s", {"X-MBX-APIKEY": key})
    log.warning("ws", extra={"url": f"wss://fstream.binance.com/ws/{lk}", "attempt": 2})
    log.info("raw %s %s", key, sec)  # lỡ in thẳng giá trị
    logging.getLogger("httpx").info("HTTP Request: GET https://x/?listenKey=%s", lk)
    try:
        raise RuntimeError(f"lỗi khi gọi với khóa {key} và bí mật {sec}")
    except RuntimeError:
        log.exception("thất bại")
    out = capture.getvalue()
    for v in (key, sec, lk):
        assert v not in out
    lines = [json.loads(line) for line in out.splitlines()]
    assert all({"ts", "level", "logger", "msg"} <= set(x) for x in lines)
    assert any(x.get("attempt") == 2 for x in lines)  # extra không bí mật vẫn giữ


def test_formatter_survives_bad_args_without_leaking():
    k = fake_key()
    register_secret(k)
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, f"args sai {k} %s %s", ("một",), None)
    out = json.loads(JsonFormatter().format(rec))
    assert k not in out["msg"] and "args sai" in out["msg"]


def test_handler_errors_never_print_raw_message(capture, capsys):
    # Python mặc định in message + args gốc ra stderr khi handler lỗi → phải tắt.
    assert logging.raiseExceptions is False
    k = fake_key()

    class Broken(logging.Handler):
        # Như StreamHandler/FileHandler chuẩn: lỗi trong emit → handleError(record).
        def emit(self, record):
            try:
                raise OSError("đĩa đầy")
            except Exception:
                self.handleError(record)

    lg = logging.getLogger("crypto_trading.broken")
    h = Broken()
    lg.addHandler(h)
    try:
        lg.error("khóa %s", k)
    finally:
        lg.removeHandler(h)
    assert k not in capsys.readouterr().err


def test_formatter_redacts_extra_keys_and_stack():
    k = fake_key()
    register_secret(k)
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "m", (), None, sinfo=f"stack {k}")
    rec.__dict__[f"field_{k}"] = k
    out = JsonFormatter().format(rec)
    assert k not in out


# --- mã lỗi ngắn --------------------------------------------------------------------------


@pytest.mark.parametrize("status,code", [
    (401, "AUTH_FAILED"), (403, "FORBIDDEN"), (404, "NOT_FOUND"), (418, "IP_BANNED"),
    (429, "RATE_LIMITED"), (400, "HTTP_400"), (503, "HTTP_503"), (302, "HTTP_UNEXPECTED"),
])
def test_error_code_for_http(status, code):
    assert error_code_for_http(status) == code


def test_error_code_for_exception_ignores_message():
    k = fake_key()

    class ReadTimeout(Exception):
        pass

    assert error_code_for_exception(ReadTimeout(k)) == "TIMEOUT"
    assert error_code_for_exception(ConnectionError(k)) == "NETWORK_ERROR"
    assert error_code_for_exception(ValueError(k)) == "VALUE_ERROR"
    assert k not in error_code_for_exception(KeyError(k))
