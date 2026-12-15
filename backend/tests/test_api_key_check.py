"""SEC-04 + BNG-02: kiểm quyền khóa API và lệnh ``ct-gateway check`` (case 0-C12..0-C16, 0-C19,
0-C20)."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from binance_gateway.client import BinanceReadClient
from binance_gateway.clock import ServerClock
from binance_gateway.ratelimit import RateGuard

from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.config.binance import KEY_VAR, SECRET_VAR, load_credentials
from crypto_trading.ops.gateway_check import run_check
from crypto_trading.ops.logging import _clear_registered_secrets_for_tests
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.security.api_key_check import (
    KeyCheckStatus,
    check_api_key,
    enforce,
    evaluate_restrictions,
)
from tests.test_logging_secrets import fake_key

FIX = Path(__file__).resolve().parents[2] / "binance_gateway" / "tests" / "fixtures"
T0 = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)
GOOD = {"ipRestrict": True, "createTime": 1, "enableReading": True, "enableWithdrawals": False,
        "enableInternalTransfer": False, "enableMargin": False, "enableFutures": True,
        "permitsUniversalTransfer": False, "enableVanillaOptions": False,
        "enableFixApiTrade": False, "enableFixReadOnly": False,
        "enableSpotAndMarginTrading": False, "enablePortfolioMarginTrading": False}


@pytest.fixture(autouse=True)
def _clean():
    _clear_registered_secrets_for_tests()
    yield
    _clear_registered_secrets_for_tests()


def ms(dt: datetime) -> int:
    return int((dt - datetime(1970, 1, 1, tzinfo=UTC)) / timedelta(milliseconds=1))


# --- đánh giá thuần -----------------------------------------------------------------------


def test_good_key_ok():
    r = evaluate_restrictions(GOOD)
    assert r.status is KeyCheckStatus.OK and r.ok and r.reasons == () and r.warnings == ()


@pytest.mark.parametrize("field,value,reason", [
    ("enableWithdrawals", True, "ENABLEWITHDRAWALS_ON"),  # 0-C12
    ("ipRestrict", False, "IPRESTRICT_OFF"),  # 0-C13
    ("enableInternalTransfer", True, "ENABLEINTERNALTRANSFER_ON"),
    ("permitsUniversalTransfer", True, "PERMITSUNIVERSALTRANSFER_ON"),
])
def test_dangerous_permission_failed(field, value, reason):
    r = evaluate_restrictions({**GOOD, field: value})
    assert r.status is KeyCheckStatus.FAILED and reason in r.reasons


def test_futures_off_failed():
    # 0-C15
    r = evaluate_restrictions({**GOOD, "enableFutures": False})
    assert r.status is KeyCheckStatus.FAILED and r.reasons == ("ENABLEFUTURES_OFF",)


@pytest.mark.parametrize("field", ["enableWithdrawals", "ipRestrict", "enableFutures",
                                   "enableInternalTransfer", "permitsUniversalTransfer"])
@pytest.mark.parametrize("value", ["false", 0, None, "MISSING"])
def test_missing_or_non_bool_never_ok(field, value):
    # Không đoán: "false" (chuỗi), 0, null, thiếu trường → không đạt.
    data = dict(GOOD)
    if value == "MISSING":
        data.pop(field)
    else:
        data[field] = value
    r = evaluate_restrictions(data)
    assert not r.ok and f"{field.upper()}_MISSING" in r.reasons


def test_missing_with_dangerous_is_failed_not_unknown():
    data = {**GOOD, "enableWithdrawals": True}
    data.pop("ipRestrict")
    assert evaluate_restrictions(data).status is KeyCheckStatus.FAILED


@pytest.mark.parametrize("bad", [None, [], "x", 1])
def test_bad_response_unknown(bad):
    assert evaluate_restrictions(bad).status is KeyCheckStatus.UNKNOWN


def test_unneeded_permissions_warn_only():
    r = evaluate_restrictions({**GOOD, "enableSpotAndMarginTrading": True, "enableMargin": True})
    assert r.ok and set(r.warnings) == {"ENABLESPOTANDMARGINTRADING_ON", "ENABLEMARGIN_ON"}


# --- gọi sàn (giả lập) --------------------------------------------------------------------


def creds():
    return load_credentials({KEY_VAR: fake_key(), SECRET_VAR: fake_key()})


def sapi(handler, synced=True):
    c = lambda: T0  # noqa: E731
    sc = ServerClock(c)
    if synced:
        sc.record(T0, ms(T0), T0)
    return BinanceReadClient("https://api.binance.com", guard=RateGuard(c), server_clock=sc,
                             clock=c, transport=httpx.MockTransport(handler))


def test_testnet_not_applicable_and_not_ok():
    r = check_api_key(BinanceEnv.TESTNET, None, None)
    assert r.status is KeyCheckStatus.NOT_APPLICABLE and not r.ok


def test_mainnet_good():
    r = check_api_key(BinanceEnv.MAINNET, sapi(lambda req: httpx.Response(200, json=GOOD)),
                      creds())
    assert r.ok


@pytest.mark.parametrize("handler,synced,code", [
    (lambda req: httpx.Response(401, json={"code": -2015, "msg": "x"}), True, "KEY_REJECTED"),
    (lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("t")), True, "TIMEOUT"),
    (lambda req: httpx.Response(200, text="<html>"), True, "BAD_JSON"),
    (lambda req: httpx.Response(429, json={}), True, "RATE_LIMITED"),
    (lambda req: httpx.Response(200, json=GOOD), False, "CLOCK_NOT_MEASURED"),
])
def test_unreadable_is_unknown_not_ok(handler, synced, code):
    # 0-C14, 0-C16 (-2015), 0-C19 (429)
    r = check_api_key(BinanceEnv.MAINNET, sapi(handler, synced), creds())
    assert r.status is KeyCheckStatus.UNKNOWN and r.reasons == (code,) and not r.ok


def test_418_is_failed():
    r = check_api_key(BinanceEnv.MAINNET, sapi(lambda req: httpx.Response(418, json={})),
                      creds())
    assert r.status is KeyCheckStatus.FAILED and r.reasons == ("IP_BANNED",)


def test_missing_client_or_credentials_unknown():
    assert check_api_key(BinanceEnv.MAINNET, None, creds()).status is KeyCheckStatus.UNKNOWN
    assert check_api_key(BinanceEnv.MAINNET, sapi(lambda r: None), None).status \
        is KeyCheckStatus.UNKNOWN


# --- HALT ---------------------------------------------------------------------------------


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def repo(request):
    return request.getfixturevalue(request.param)


def test_enforce_halts_only_on_failed(repo):
    s = SafetySupervisor(repo, "safety-1", clock=lambda: T0)
    s.resume("USER_RESUME", trigger_source="dashboard", actor="user")
    assert not enforce(evaluate_restrictions(GOOD), s)
    assert not enforce(evaluate_restrictions(None), s)  # UNKNOWN không HALT
    assert s.state is SafetyState.ACTIVE
    assert enforce(evaluate_restrictions({**GOOD, "enableWithdrawals": True}), s)
    last = repo.last_safety()
    assert (last.to_state, last.reason_code, last.trigger_source) == (
        "HALTED", "API_KEY_UNSAFE", "api-key-check")


def test_enforce_ip_banned_reason(repo):
    s = SafetySupervisor(repo, "safety-1", clock=lambda: T0)
    enforce(check_api_key(BinanceEnv.MAINNET, sapi(lambda req: httpx.Response(418, json={})),
                          creds()), s)
    assert repo.last_safety().reason_code == "IP_BANNED"


# --- lệnh ct-gateway check ----------------------------------------------------------------


def fake_binance(env: str, *, restrictions=GOOD, symbols_status="TRADING", skew_ms=0):
    ei = json.loads((FIX / f"exchange_info_{env}_2026-12-15.json").read_text())
    for s in ei["symbols"]:
        s["status"] = symbols_status
    seen: list[httpx.Request] = []

    def h(req: httpx.Request):
        seen.append(req)
        if req.url.path == "/fapi/v1/time":
            return httpx.Response(200, json={"serverTime": ms(T0) + skew_ms},
                                  headers={"x-mbx-used-weight-1m": "1"})
        if req.url.path == "/fapi/v1/exchangeInfo":
            return httpx.Response(200, json=ei, headers={"x-mbx-used-weight-1m": "2"})
        if req.url.path == "/sapi/v1/account/apiRestrictions":
            return httpx.Response(200, json=restrictions)
        return httpx.Response(404, json={})

    return httpx.MockTransport(h), seen


def run(env, transport):
    out = io.StringIO()
    code = run_check(env, out, transport=transport, clock=lambda: T0)
    return code, out.getvalue()


def test_check_testnet_ok_without_keys():
    t, seen = fake_binance("testnet")
    code, out = run({"CT_BINANCE_ENV": "TESTNET"}, t)
    assert code == 0, out
    assert "demo-fapi.binance.com" in out and "BTCUSDT" in out and "không áp dụng" in out
    assert {r.url.host for r in seen} == {"demo-fapi.binance.com"}  # không chạm mainnet


def test_check_mainnet_ok_and_never_prints_secrets():
    t, seen = fake_binance("mainnet")
    k, s = fake_key(), fake_key()
    code, out = run({"CT_BINANCE_ENV": "MAINNET", KEY_VAR: k, SECRET_VAR: s}, t)
    assert code == 0, out
    assert k not in out and s not in out
    assert {r.url.host for r in seen} == {"fapi.binance.com", "api.binance.com"}


def test_check_mainnet_dangerous_key_fails():
    t, _ = fake_binance("mainnet", restrictions={**GOOD, "enableWithdrawals": True})
    code, out = run({"CT_BINANCE_ENV": "MAINNET", KEY_VAR: fake_key(), SECRET_VAR: fake_key()},
                    t)
    assert code == 1 and "FAILED" in out and "ENABLEWITHDRAWALS_ON" in out


@pytest.mark.parametrize("env", [{}, {"CT_BINANCE_ENV": "mainnet"},
                                 {"CT_BINANCE_ENV": "MAINNET"}])
def test_check_config_errors_exit_2(env):
    t, seen = fake_binance("mainnet")
    code, _ = run(env, t)
    assert code == 2 and seen == []  # cấu hình sai → không gọi mạng


def test_check_symbol_not_trading_fails():
    t, _ = fake_binance("testnet", symbols_status="SETTLING")
    code, out = run({"CT_BINANCE_ENV": "TESTNET"}, t)
    assert code == 1 and "status=SETTLING" in out


def test_check_clock_skew_fails():
    t, _ = fake_binance("testnet", skew_ms=1500)
    code, out = run({"CT_BINANCE_ENV": "TESTNET"}, t)
    assert code == 1 and "SKEW_TOO_HIGH" in out
