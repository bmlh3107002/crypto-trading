"""SEC-01, SEC-02: mật khẩu, đăng nhập, phiên, khóa tạm, CSRF, route công khai
(case 0-C06..0-C10, 0-C11 phần đăng nhập)."""

from __future__ import annotations

import io
import json
import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.auth.web import PUBLIC_PATHS, SESSION_COOKIE
from crypto_trading.config.auth import (
    PASSWORD_HASH_VAR,
    PUBLIC_URL_VAR,
    check_public_url,
    load_auth_config,
)
from crypto_trading.config.binance import ConfigError
from crypto_trading.ops.logging import _clear_registered_secrets_for_tests, configure_logging
from crypto_trading.security import password as pw
from crypto_trading.security.password import (
    PasswordHashError,
    hash_password,
    parse_hash,
    verify_password,
)

URL = "https://ct.tail1234.ts.net"
PASSWORD = "dung-mat-khau-dai-12"
T0 = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)
HASH = hash_password(PASSWORD, n=2**14)  # n nhỏ nhất cho phép → test nhanh


@pytest.fixture(autouse=True)
def _clean():
    _clear_registered_secrets_for_tests()
    yield
    _clear_registered_secrets_for_tests()


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


# --- băm mật khẩu --------------------------------------------------------------------------


def test_hash_roundtrip_and_salted():
    h = parse_hash(HASH)
    assert verify_password(PASSWORD, h)
    assert not verify_password(PASSWORD + "x", h)
    assert not verify_password(PASSWORD.upper(), h)
    assert hash_password(PASSWORD, n=2**14) != HASH  # muối ngẫu nhiên
    assert PASSWORD not in HASH


def test_hash_reference_value_with_fixed_salt():
    # Giá trị tham chiếu tính độc lập bằng hashlib.scrypt (cùng tham số) — khóa định dạng chuỗi.
    import base64
    import hashlib

    salt = bytes(range(16))
    want = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    h = hash_password(PASSWORD, n=2**14, salt=salt)
    assert h == (f"scrypt:16384:8:1:{base64.b64encode(salt).decode()}:"
                 f"{base64.b64encode(want).decode()}")


def test_hash_is_env_file_safe():
    # Dán thẳng vào .env (shell, Docker Compose, PowerShell) không bị hiểu sai: không có $ ` " ' \
    # khoảng trắng hay #.
    import re

    for _ in range(20):
        h = hash_password(PASSWORD, n=2**14)
        assert re.fullmatch(r"scrypt:[0-9]+:[0-9]+:[0-9]+:[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+", h)


def test_old_dollar_format_rejected():
    with pytest.raises(PasswordHashError):
        parse_hash(HASH.replace(":", "$"))


@pytest.mark.parametrize("bad", ["", "short", "x" * 11, "x" * 1025, None])
def test_hash_rejects_bad_passwords(bad):
    with pytest.raises(ValueError):
        hash_password(bad)


@pytest.mark.parametrize("bad", [
    "", "plain", "bcrypt:1:2:3:4:5", "scrypt:16384:8:1:AAAA", HASH.replace("scrypt", "SCRYPT"),
    HASH.replace(":16384:", ":1024:"),  # n quá yếu
    HASH.replace(":16384:", ":20000:"),  # không phải lũy thừa 2
    HASH.replace(":8:1:", ":1:1:"),  # r khác
    HASH.rsplit(":", 1)[0] + ":!!!notbase64",
    HASH.rsplit(":", 1)[0] + ":" + "QUFB",  # khóa 3 byte
    "scrypt:16384:8:1:QUFB:" + HASH.rsplit(":", 1)[1],  # muối 3 byte
])
def test_parse_hash_rejects_weak_or_broken(bad):
    with pytest.raises(PasswordHashError):
        parse_hash(bad)


@pytest.mark.parametrize("bad", [None, 123, "", "x" * 1025, b"bytes"])
def test_verify_rejects_non_str(bad):
    assert verify_password(bad, parse_hash(HASH)) is False


def test_hash_cli_never_prints_password(capsys):
    answers = iter([PASSWORD, PASSWORD])
    assert pw.main([], ask=lambda _: next(answers)) == 0
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err
    line = out.out.strip()
    assert line.startswith(f"{PASSWORD_HASH_VAR}=scrypt:")
    assert verify_password(PASSWORD, parse_hash(line.split("=", 1)[1]))


@pytest.mark.parametrize("answers,code", [([PASSWORD, PASSWORD + "x"], 1), (["ngan", "ngan"], 1)])
def test_hash_cli_mismatch_or_short(answers, code, capsys):
    it = iter(answers)
    assert pw.main([], ask=lambda _: next(it)) == code
    assert "scrypt:" not in capsys.readouterr().out


@pytest.mark.parametrize("raw", [PASSWORD.encode() + b"\r\n", PASSWORD.encode() + b"\n",
                                 PASSWORD.encode(),
                                 b"\xef\xbb\xbf" + PASSWORD.encode() + b"\r\n"])
def test_hash_cli_stdin_prints_only_hash(raw, capsys):
    # Script cài đặt Windows: mật khẩu qua stdin (không qua tham số / biến môi trường).
    import io
    assert pw.main(["--stdin"], stdin=io.BytesIO(raw)) == 0
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err
    line = out.out.strip()
    assert line.startswith("scrypt:") and "\n" not in line
    assert verify_password(PASSWORD, parse_hash(line))


def test_hash_cli_stdin_unicode_password(capsys):
    import io
    secret = "mật-khẩu-đủ-dài-ố"
    assert pw.main(["--stdin"], stdin=io.BytesIO(secret.encode() + b"\r\n")) == 0
    assert verify_password(secret, parse_hash(capsys.readouterr().out.strip()))


@pytest.mark.parametrize("raw", [b"ngan\n", b"\n", b"", b"\xff\xfe-khong-phai-utf8-du-dai\n"])
def test_hash_cli_stdin_rejects(raw, capsys):
    import io
    assert pw.main(["--stdin"], stdin=io.BytesIO(raw)) == 1
    assert "scrypt:" not in capsys.readouterr().out


def test_hash_cli_unknown_args():
    assert pw.main(["--mat-khau", "x"]) == 2


# --- cấu hình -----------------------------------------------------------------------------


@pytest.mark.parametrize("raw,ok", [
    (URL, URL), (URL + "/", URL), ("http://localhost:8090", "http://localhost:8090"),
    ("http://127.0.0.1:8090", "http://127.0.0.1:8090"),
])
def test_public_url_ok(raw, ok):
    assert check_public_url(raw) == ok


@pytest.mark.parametrize("raw", [None, "", "ct.ts.net", "http://ct.tail1234.ts.net",
                                 URL + "/path", URL + "?x=1", "https://user:pw@ct.ts.net",
                                 "ftp://ct.ts.net", "http://192.168.1.5:8090"])
def test_public_url_rejected(raw):
    with pytest.raises(ConfigError):
        check_public_url(raw)


def test_auth_config_missing_or_bad_hash_refuses_start():
    # 0-C06
    with pytest.raises(ConfigError, match="Thiếu"):
        load_auth_config({PUBLIC_URL_VAR: URL})
    with pytest.raises(ConfigError) as e:
        load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH.replace(":8:1:", ":1:1:")})
    assert HASH.rsplit(":", 1)[1] not in str(e.value)  # không in chuỗi băm
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    assert HASH not in repr(cfg)


# --- API ----------------------------------------------------------------------------------


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app_repo(sqlite_file_repo):
    return sqlite_file_repo


@pytest.fixture
def client(app_repo, clock):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(app_repo, cfg, clock=clock, binance_env="TESTNET")
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        yield c


def login(c, password=PASSWORD):
    return c.post("/api/auth/login", json={"password": password})


def test_public_paths_are_exactly_the_allowed_ones():
    assert PUBLIC_PATHS == {"/api/health", "/api/auth/login"}


def test_every_non_public_route_requires_session(client):
    # 0-C07: liệt kê mọi route của app — route mới quên bảo vệ sẽ bị bắt ở đây.
    routes = [(m, r.path) for r in client.app.routes if hasattr(r, "methods")
              for m in r.methods if m != "HEAD"]
    assert ("GET", "/api/status") in routes
    for method, path in routes:
        resp = client.request(method, path, json={"password": "x"})
        if path in PUBLIC_PATHS:
            assert resp.status_code != 401, (method, path)
        else:
            assert resp.status_code == 401, (method, path)


def test_health_public_and_reveals_nothing(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_login_flow_cookie_flags_and_status(client, app_repo):
    r = login(client)
    assert r.status_code == 200
    sc = r.headers["set-cookie"]
    assert sc.startswith(f"{SESSION_COOKIE}=")
    for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert flag.lower() in sc.lower()
    assert "domain" not in sc.lower()  # cookie __Host- không được có Domain
    s = client.get("/api/status").json()
    disks = s.pop("disks")
    assert s.pop("backup")["state"] == "DISABLED"
    assert s.pop("telegram")["setup"] == "OFF"
    assert s.pop("entry_blocks")  # chưa nối nguồn nào → chặn (tests/test_entry_gate.py)
    assert s == {"safety": "PAUSED", "mode": "PAPER", "allows_new_orders": False,
                 "allowed_symbols": [],
                 "binance_env": "TESTNET", "ip_ban": None,
                 "api_key_check": "NOT_RUN", "api_key_reasons": [],
                 "api_key_warnings": [], "market_data": "NONE", "clock": None,
                 "candle_sources": [], "official_sources": []}
    assert [d["name"] for d in disks] == ["docker"]
    assert client.get("/api/auth/me").json() == {"authenticated": True}
    ev = app_repo.login_events()[0]
    assert ev.outcome == "SUCCESS" and ev.reason_code is None


def test_wrong_password_401_generic_and_logged(client, app_repo):
    r = login(client, "sai-mat-khau-123")
    assert r.status_code == 401 and r.json()["detail"] == "Sai mật khẩu"
    assert SESSION_COOKIE not in r.headers.get("set-cookie", "")
    assert app_repo.login_events()[0].reason_code == "BAD_PASSWORD"
    assert client.get("/api/status").status_code == 401


@pytest.mark.parametrize("body", [{}, {"password": ""}, {"password": "x" * 1025},
                                  {"password": PASSWORD, "remember": True}, {"password": 123}])
def test_login_rejects_bad_body(client, body):
    assert client.post("/api/auth/login", json=body).status_code == 422


def test_lockout_even_correct_password_rejected_then_doubles(client, clock, app_repo):
    # 0-C08
    for _ in range(4):
        assert login(client, "sai-mat-khau-123").status_code == 401
    assert login(client, "sai-mat-khau-123").status_code == 423  # lần 5 → khóa 1 phút
    r = login(client)  # đúng mật khẩu trong lúc khóa
    assert r.status_code == 423 and "set-cookie" not in r.headers
    assert app_repo.login_events()[0].outcome == "LOCKED_OUT"
    clock.t += timedelta(minutes=1)
    for _ in range(4):
        assert login(client, "sai-mat-khau-123").status_code == 401
    r = login(client, "sai-mat-khau-123")
    assert r.status_code == 423 and "120" in r.json()["detail"]  # lần khóa 2: 2 phút
    clock.t += timedelta(minutes=2)
    assert login(client).status_code == 200  # đúng → đặt lại bộ đếm
    for _ in range(4):
        assert login(client, "sai-mat-khau-123").status_code == 401


def test_lockout_does_not_verify_password_while_locked(app_repo, clock):
    calls = []
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})

    def verify(p):
        calls.append(p)
        return False

    app = create_app(app_repo, cfg, clock=clock, verify=verify, binance_env="TESTNET")
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        for _ in range(5):
            login(c, "x")
        n = len(calls)
        login(c, "y")
        assert len(calls) == n


def test_session_idle_and_max_expiry(client, clock):
    # 0-C10
    login(client)
    clock.t += timedelta(minutes=29)
    assert client.get("/api/status").status_code == 200
    clock.t += timedelta(minutes=31)
    assert client.get("/api/status").status_code == 401
    login(client)
    for _ in range(17):  # giữ hoạt động nhưng vượt 8 giờ
        clock.t += timedelta(minutes=29)
        client.get("/api/status")
    assert client.get("/api/status").status_code == 401


def test_logout_invalidates_session(client):
    login(client)
    cookie = client.cookies.get(SESSION_COOKIE)
    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.set(SESSION_COOKIE, cookie)  # dùng lại cookie cũ
    assert client.get("/api/status").status_code == 401


def test_login_replaces_old_session(client):
    login(client)
    old = client.cookies.get(SESSION_COOKIE)
    login(client)
    new = client.cookies.get(SESSION_COOKIE)
    assert old != new
    client.cookies.set(SESSION_COOKIE, old)
    assert client.get("/api/status").status_code == 401


@pytest.mark.parametrize("cookie", ["", "x", "a" * 300, "../../etc", "abc;def"])
def test_forged_cookie_rejected(client, cookie):
    client.cookies.set(SESSION_COOKIE, cookie)
    assert client.get("/api/status").status_code == 401


# --- CSRF / Host --------------------------------------------------------------------------


@pytest.mark.parametrize("origin", [None, "https://evil.example", URL + ".evil.example",
                                    "http://ct.tail1234.ts.net", "null"])
def test_write_with_bad_origin_blocked_and_audited(client, app_repo, origin):
    # 0-C09 — kể cả đăng nhập (login CSRF)
    headers = {"Origin": origin} if origin else {}
    c = TestClient(client.app, base_url=URL)
    r = c.post("/api/auth/login", json={"password": PASSWORD}, headers=headers)
    assert r.status_code == 403
    assert "set-cookie" not in r.headers
    a = app_repo.audit()[0]
    assert (a.action, a.outcome) == ("access.csrf_blocked", "REJECTED")


def test_logged_in_write_with_bad_origin_blocked(client):
    login(client)
    r = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.get("/api/status").status_code == 200  # phiên không bị đăng xuất


@pytest.mark.parametrize("host", ["evil.example", "ct.tail1234.ts.net.evil.example", "1.2.3.4"])
def test_unknown_host_rejected_dns_rebinding(client, host):
    r = client.get("/api/health", headers={"Host": host})
    assert r.status_code == 400


# --- nhập lại mật khẩu --------------------------------------------------------------------


def test_reauth_once_within_window(client, clock):
    login(client)
    auth = client.app.state.auth

    from starlette.requests import Request

    def req():
        s = auth.store.get(client.cookies.get(SESSION_COOKIE), clock())
        r = Request({"type": "http", "headers": [], "method": "POST", "path": "/"})
        r.state.session = s
        return r

    assert auth.require_reauth(req()) is False
    assert client.post("/api/auth/reauth", json={"password": PASSWORD}).status_code == 200
    assert auth.require_reauth(req()) is True
    assert auth.require_reauth(req()) is False  # dùng một lần
    client.post("/api/auth/reauth", json={"password": PASSWORD})
    clock.t += timedelta(minutes=5, seconds=1)
    assert auth.require_reauth(req()) is False  # quá hạn


def test_reauth_wrong_password_counts_toward_lockout(client, app_repo):
    login(client)
    for _ in range(4):
        assert client.post("/api/auth/reauth", json={"password": "sai-123456789"}).status_code \
            == 401
    assert client.post("/api/auth/reauth", json={"password": "sai-123456789"}).status_code == 423
    assert app_repo.login_events()[1].reason_code == "BAD_REAUTH"


def test_reauth_requires_session(client):
    assert client.post("/api/auth/reauth", json={"password": PASSWORD}).status_code == 401


# --- không lộ mật khẩu --------------------------------------------------------------------


def test_password_never_in_logs_or_db(client, app_repo):
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    try:
        login(client, "sai-mat-khau-AAA")
        login(client)
        client.post("/api/auth/reauth", json={"password": PASSWORD})
    finally:
        logging.getLogger().handlers.clear()
    dump = buf.getvalue() + json.dumps([e.model_dump(mode="json") for e in app_repo.login_events()]
                                       + [a.model_dump(mode="json") for a in app_repo.audit()])
    for secret in (PASSWORD, "sai-mat-khau-AAA", HASH):
        assert secret not in dump


def test_correct_login_resets_failures_and_lock_length(client, clock):
    # Sai 3 lần, đúng 1 lần → bộ đếm về 0: sai thêm 4 lần vẫn chưa khóa.
    for _ in range(3):
        login(client, "sai-mat-khau-123")
    assert login(client).status_code == 200
    for _ in range(4):
        assert login(client, "sai-mat-khau-123").status_code == 401
    # Đã từng khóa 2 lần rồi đăng nhập đúng → lần khóa kế tiếp quay về 1 phút (không 4 phút).
    login(client, "sai-mat-khau-123")  # lần 5 → khóa 1 phút
    clock.t += timedelta(minutes=1)
    for _ in range(5):
        login(client, "sai-mat-khau-123")  # khóa 2 phút
    clock.t += timedelta(minutes=2)
    assert login(client).status_code == 200
    for _ in range(4):
        login(client, "sai-mat-khau-123")
    r = login(client, "sai-mat-khau-123")
    assert r.status_code == 423 and "60 giây" in r.json()["detail"]
