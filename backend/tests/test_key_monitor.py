"""Kiểm quyền khóa khi backend chạy (OPS-01 nối SEC-04): HALT, 418, thử lại có backoff."""

from __future__ import annotations

import io
import json
import logging
import re
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.config.binance import KEY_VAR, SECRET_VAR
from crypto_trading.ops.key_monitor import (
    MAX_RETRY,
    KeyCheckMonitor,
    binance_key_check,
    retry_delay,
)
from crypto_trading.ops.logging import (
    JsonFormatter,
    _clear_registered_secrets_for_tests,
    configure_logging,
)
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.security.api_key_check import KeyCheckResult, KeyCheckStatus
from tests.test_api_key_check import GOOD, T0, ms
from tests.test_auth import HASH, PASSWORD
from tests.test_logging_secrets import fake_key

URL = "https://localhost:8090"


@pytest.fixture(autouse=True)
def _clean():
    _clear_registered_secrets_for_tests()
    yield
    _clear_registered_secrets_for_tests()


@pytest.fixture
def safety(sqlite_file_repo):
    return SafetySupervisor(sqlite_file_repo, "safety-1", clock=lambda: T0)


def fixed(*results):
    it = iter(results)

    def run():
        r = next(it)
        if isinstance(r, BaseException):
            raise r
        return r
    return run


OK = KeyCheckResult(KeyCheckStatus.OK)
UNKNOWN = KeyCheckResult(KeyCheckStatus.UNKNOWN, ("TIMEOUT",))
FAILED = KeyCheckResult(KeyCheckStatus.FAILED, ("ENABLEWITHDRAWALS_ON",))


# --- backoff ------------------------------------------------------------------------------


def test_retry_delay_doubles_and_caps():
    assert [retry_delay(i).total_seconds() for i in range(1, 6)] == [60, 120, 240, 480, 900]
    assert retry_delay(50) == MAX_RETRY == timedelta(minutes=15)
    with pytest.raises(ValueError):
        retry_delay(0)


def test_unknown_retries_with_backoff_until_settled(safety):
    waits = []
    m = KeyCheckMonitor(fixed(UNKNOWN, UNKNOWN, UNKNOWN, OK), safety)
    m.run_until_settled(wait=lambda s: waits.append(s) or False)
    assert waits == [60, 120, 240] and m.snapshot.status == "OK" and m.attempts == 4


def test_stop_ends_retry_loop(safety):
    m = KeyCheckMonitor(fixed(UNKNOWN, OK), safety)
    m.run_until_settled(wait=lambda s: True)
    assert m.snapshot.status == "UNKNOWN" and m.attempts == 1


@pytest.mark.parametrize("final", [OK, FAILED, KeyCheckResult(KeyCheckStatus.NOT_APPLICABLE)])
def test_settled_results_do_not_retry(safety, final):
    m = KeyCheckMonitor(fixed(final), safety)
    m.run_until_settled(wait=lambda s: pytest.fail("không được thử lại"))
    assert m.attempts == 1


# --- HALT ---------------------------------------------------------------------------------


def test_failed_halts(safety):
    # 0-C12 chạy thật lúc khởi động
    m = KeyCheckMonitor(fixed(FAILED), safety)
    m.check_once()
    assert safety.state is SafetyState.HALTED
    assert safety.last().reason_code == "API_KEY_UNSAFE"
    assert m.snapshot.status == "FAILED" and m.snapshot.reasons == ("ENABLEWITHDRAWALS_ON",)


def test_unknown_does_not_halt(safety):
    KeyCheckMonitor(fixed(UNKNOWN), safety).check_once()
    assert safety.state is not SafetyState.HALTED


def test_unexpected_error_is_unknown_never_ok(safety, caplog):
    secret = "https://x/?signature=" + "a" * 64
    m = KeyCheckMonitor(fixed(RuntimeError(secret)), safety)
    with caplog.at_level(logging.ERROR):
        r = m.check_once()
    assert r.status is KeyCheckStatus.UNKNOWN and r.reasons == ("CHECK_ERROR",)
    assert m.snapshot.status == "UNKNOWN"
    assert all(secret not in rec.getMessage() and secret not in str(rec.__dict__)
               for rec in caplog.records)


def test_halt_write_failure_does_not_crash(safety, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(safety, "halt", boom)
    m = KeyCheckMonitor(fixed(FAILED), safety)
    assert m.check_once().status is KeyCheckStatus.FAILED
    assert m.snapshot.status == "FAILED"


def test_snapshot_running_then_result(safety):
    seen = []
    m = KeyCheckMonitor(lambda: seen.append(m.snapshot.status) or OK, safety)
    assert m.snapshot.status == "NOT_RUN"
    m.check_once()
    assert seen == ["RUNNING"] and m.snapshot.status == "OK"


# --- hàm kiểm thật (mạng giả lập) ----------------------------------------------------------


def mainnet_env():
    return {KEY_VAR: fake_key(), SECRET_VAR: fake_key()}


def transport(sapi_response, time_response=None, calls=None):
    def handler(req: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(req.url.path)
        if req.url.path == "/fapi/v1/time":
            return time_response or httpx.Response(200, json={"serverTime": ms(T0)})
        return sapi_response
    return httpx.MockTransport(handler)


def test_real_check_good_key(safety):
    calls = []
    run = binance_key_check(mainnet_env(), BinanceEnv.MAINNET, safety,
                            transport=transport(httpx.Response(200, json=GOOD), calls=calls),
                            clock=lambda: T0)
    assert run().status is KeyCheckStatus.OK
    assert calls == ["/fapi/v1/time", "/sapi/v1/account/apiRestrictions"]


def test_real_check_withdrawals_on_halts_via_monitor(safety):
    run = binance_key_check(mainnet_env(), BinanceEnv.MAINNET, safety,
                            transport=transport(httpx.Response(
                                200, json={**GOOD, "enableWithdrawals": True})),
                            clock=lambda: T0)
    KeyCheckMonitor(run, safety).check_once()
    assert safety.state is SafetyState.HALTED


@pytest.mark.parametrize("where", ["time", "sapi"])
def test_418_anywhere_halts_ip_banned(safety, where):
    # 0-C20: on_ban → HALT ngay, kể cả khi 418 đến ở bước đo giờ.
    banned = httpx.Response(418, json={"code": -1003, "msg": "banned"})
    t = (transport(httpx.Response(200, json=GOOD), time_response=banned) if where == "time"
         else transport(banned))
    run = binance_key_check(mainnet_env(), BinanceEnv.MAINNET, safety, transport=t,
                            clock=lambda: T0)
    r = run()
    assert r.status is KeyCheckStatus.FAILED and r.reasons == ("IP_BANNED",)
    assert safety.state is SafetyState.HALTED and safety.last().reason_code == "IP_BANNED"
    # HALT đến từ on_ban NGAY lúc nhận 418 (trước khi kết quả kiểm khóa được đánh giá).
    assert safety.last().trigger_source == "binance-gateway"


def test_time_unreachable_unknown_no_sapi_call(safety):
    calls = []
    t = transport(httpx.Response(200, json=GOOD), time_response=httpx.Response(503, text="x"),
                  calls=calls)
    r = binance_key_check(mainnet_env(), BinanceEnv.MAINNET, safety, transport=t,
                          clock=lambda: T0)()
    assert r.status is KeyCheckStatus.UNKNOWN and r.reasons[0].startswith("TIME_")
    assert calls == ["/fapi/v1/time"]  # chưa đo được giờ → không ký request nào
    assert safety.state is not SafetyState.HALTED


def test_testnet_no_network(safety):
    t = httpx.MockTransport(lambda req: pytest.fail("TESTNET không được gọi /sapi"))
    r = binance_key_check({}, BinanceEnv.TESTNET, safety, transport=t)()
    assert r.status is KeyCheckStatus.NOT_APPLICABLE


def test_bad_credentials_unknown(safety):
    r = binance_key_check({KEY_VAR: "ngắn"}, BinanceEnv.MAINNET, safety)()
    assert r.status is KeyCheckStatus.UNKNOWN and r.reasons == ("BAD_CREDENTIALS",)


def test_key_never_in_logs(safety):
    # 0-C11: luồng thật (ký request) + log JSON → khóa / secret / chữ ký không xuất hiện.
    env = mainnet_env()
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(h)
    old = root.level
    root.setLevel(logging.DEBUG)
    try:
        for resp in (httpx.Response(200, json=GOOD), httpx.Response(401, json={"code": -2015}),
                     httpx.Response(200, json={**GOOD, "ipRestrict": False})):
            run = binance_key_check(env, BinanceEnv.MAINNET, safety, transport=transport(resp),
                                    clock=lambda: T0)
            KeyCheckMonitor(run, safety).check_once()
    finally:
        root.removeHandler(h)
        root.setLevel(old)
    out = buf.getvalue()
    assert out  # có log thật
    for line in out.splitlines():
        json.loads(line)
    assert env[KEY_VAR] not in out and env[SECRET_VAR] not in out
    assert not re.search(r"signature=[0-9a-f]{8}", out)  # chữ ký thật (hex) không bao giờ ra log


def test_configure_logging_silences_httpx_info():
    buf = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    try:
        configure_logging("DEBUG", stream=buf)
        logging.getLogger("httpx").info("HTTP Request: GET https://x/?signature=" + "ab" * 32)
        logging.getLogger("binance_gateway").info("binance GET /fapi/v1/time 200")
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/1.1" %d', "1.2.3.4", "GET", "/api/x?listenKey=abc", 200)
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
        for h in saved[0]:
            root.addHandler(h)
        root.setLevel(saved[1])
        logging.getLogger("httpx").setLevel(logging.NOTSET)
        logging.getLogger("httpcore").setLevel(logging.NOTSET)
        logging.getLogger("uvicorn.access").setLevel(logging.NOTSET)
    out = buf.getvalue()
    assert "signature" not in out and "/fapi/v1/time 200" in out
    assert "/api/x" not in out  # access log uvicorn (có query) không bao giờ ra


# --- nối vào app --------------------------------------------------------------------------


def test_app_lifespan_runs_monitor_and_status_shows_result(sqlite_file_repo, safety):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    m = KeyCheckMonitor(fixed(FAILED), safety)
    app = create_app(sqlite_file_repo, cfg, binance_env="MAINNET", clock=lambda: T0,
                     key_monitor=m)
    with TestClient(app, base_url=URL, headers={"Origin": URL}):
        m._thread.join(5)
        assert m.snapshot.status == "FAILED"
    assert safety.state is SafetyState.HALTED


def test_status_api_shows_reasons_and_warnings(sqlite_file_repo, safety):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    m = KeyCheckMonitor(fixed(KeyCheckResult(KeyCheckStatus.FAILED, ("IPRESTRICT_OFF",),
                                             ("ENABLEMARGIN_ON",))), safety)
    app = create_app(sqlite_file_repo, cfg, binance_env="MAINNET", clock=lambda: T0,
                     key_monitor=m)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        m._thread.join(5)
        assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
        s = c.get("/api/status").json()
    assert s["api_key_check"] == "FAILED" and s["safety"] == "HALTED"
    assert s["api_key_reasons"] == ["IPRESTRICT_OFF"]
    assert s["api_key_warnings"] == ["ENABLEMARGIN_ON"]
