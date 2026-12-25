"""MAN-03: đọc tài khoản người dùng. Bảng case CL-C16.. ở ``docs/giai-doan/CL-canh-lenh.md``."""

from __future__ import annotations

import io
import json
import logging
from datetime import timedelta
from decimal import Decimal as D

import httpx
import pytest
from binance_gateway.announcements import Announcement, AnnouncementError, Heard

from crypto_trading.account import feed as feed_mod
from crypto_trading.account.feed import AccountStatus as St
from crypto_trading.account.feed import ReadProblem as P
from crypto_trading.account.feed import classify
from crypto_trading.account.reader import MAX_SYMBOLS, weight
from crypto_trading.api.main import build_monitors
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.config.account import AccountConfig, AccountSetup, load_account
from crypto_trading.config.binance import endpoints_for
from crypto_trading.contracts.account import ExitKind as K
from crypto_trading.contracts.account import ExitNote as N
from crypto_trading.contracts.account import Protection as Pr
from crypto_trading.ops import account_check
from crypto_trading.ops.logging import configure_logging
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.security.api_key_check import KeyCheckStatus, evaluate_view_key

from .account_exchange import (
    GOOD_KEY,
    KEYS,
    T0,
    Exchange,
    algo,
    order,
    recorded_exit,
    recorded_short,
    risk,
)

MAIN, TEST = BinanceEnv.MAINNET, BinanceEnv.TESTNET


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    before, level, raising = list(root.handlers), root.level, logging.raiseExceptions
    levels = {n: logging.getLogger(n).level for n in ("httpx", "httpcore", "uvicorn.access")}
    yield
    root.handlers[:], logging.raiseExceptions = before, raising
    root.setLevel(level)
    for n, v in levels.items():
        logging.getLogger(n).setLevel(v)


def read(x: Exchange, env: BinanceEnv = TEST):
    f = x.feed(env)
    f.run_once()
    return f.view()


def only(x: Exchange):
    v = read(x)
    assert v.status is St.OK, (v.problem, v.detail)
    (p,) = v.account.positions
    return p


def holding(*algos, orders=(), **over) -> Exchange:
    x = Exchange()
    x.risks, x.algos, x.orders = [risk(**over)], list(algos), list(orders)
    return x


def error(status: int, code: int | None = None) -> httpx.Response:
    return httpx.Response(status, json={"code": code, "msg": "IP 1.2.3.4 K"} if code else {})


# --- cấu hình --------------------------------------------------------------------------------

ENV = {"CT_ACCOUNT_ENV": "MAINNET", "CT_ACCOUNT_API_KEY": "a" * 64,
       "CT_ACCOUNT_API_SECRET": "b" * 64}


@pytest.mark.parametrize("over,setup", [
    ({}, "READY"), ({"CT_ACCOUNT_API_KEY": f"  {'a' * 64}\n"}, "READY"),
    ({"CT_ACCOUNT_ENV": ""}, "NO_ENV"), ({"CT_ACCOUNT_ENV": "mainnet"}, "BAD_ENV"),
    ({"CT_ACCOUNT_API_KEY": ""}, "NO_KEY"), ({"CT_ACCOUNT_API_KEY": "a" * 63 + "$"}, "BAD_KEY"),
    ({"CT_ACCOUNT_API_SECRET": " "}, "NO_SECRET"), ({"CT_ACCOUNT_API_SECRET": "b"}, "BAD_SECRET"),
    ({"CT_ACCOUNT_API_SECRET": "a" * 64}, "SAME_VALUES"),
    ({"CT_BINANCE_API_KEY": "a" * 64}, "SAME_AS_BOT"),
    ({"CT_BINANCE_API_KEY": "c" * 64}, "READY"),
    (dict.fromkeys(ENV, ""), "OFF"),
    ({"CT_ACCOUNT_API_KEY": "", "CT_ACCOUNT_API_SECRET": ""}, "NO_KEY"),
])
def test_setup(over, setup):
    cfg = load_account(ENV | over)
    assert cfg.setup is AccountSetup(setup)
    assert (cfg.credentials is not None) == (cfg.env is not None) == (setup == "READY")
    if setup == "READY":
        assert cfg.env is MAIN
        assert (cfg.credentials.api_key.reveal(), cfg.credentials.api_secret.reveal()) \
            == ("a" * 64, "b" * 64)
    assert load_account({}).setup is AccountSetup.OFF


def test_malformed_key_is_still_masked_in_logs(caplog):
    from crypto_trading.ops.logging import redact
    raw = "Xy9" * 20 + "!"
    load_account(ENV | {"CT_ACCOUNT_API_KEY": raw})
    assert raw not in redact(f"khóa {raw}")
    load_account(ENV | {"CT_ACCOUNT_API_SECRET": "8kytu-ab"})
    assert "8kytu-ab" not in redact("khóa 8kytu-ab")


# --- quyền khóa ------------------------------------------------------------------------------

def test_view_key_needs_only_reading():
    r = evaluate_view_key(GOOD_KEY)
    assert (r.status, r.reasons, r.warnings) == (KeyCheckStatus.OK, (), ())
    r = evaluate_view_key(GOOD_KEY | {"enableFutures": True, "enableMargin": True})
    assert r.ok and r.warnings == ("ENABLEFUTURES_ON", "ENABLEMARGIN_ON")


@pytest.mark.parametrize("name,bad,reason", [
    ("enableReading", False, "ENABLEREADING_OFF"), ("ipRestrict", False, "IPRESTRICT_OFF"),
    ("enableWithdrawals", True, "ENABLEWITHDRAWALS_ON"),
    ("enableInternalTransfer", True, "ENABLEINTERNALTRANSFER_ON"),
    ("permitsUniversalTransfer", True, "PERMITSUNIVERSALTRANSFER_ON"),
])
def test_view_key_with_a_wrong_or_unknown_permission(name, bad, reason):
    r = evaluate_view_key(GOOD_KEY | {name: bad})
    assert (r.status, r.reasons) == (KeyCheckStatus.FAILED, (reason,))
    for unknown in ({k: v for k, v in GOOD_KEY.items() if k != name}, GOOD_KEY | {name: "false"}):
        r = evaluate_view_key(unknown)
        assert (r.status, r.reasons) == (KeyCheckStatus.UNKNOWN, (f"{name.upper()}_MISSING",))
    assert evaluate_view_key([]).status is KeyCheckStatus.UNKNOWN


# --- số dư và vị thế -------------------------------------------------------------------------

def test_no_position():
    v = read(Exchange())
    a = v.account
    assert (v.status, v.env, v.problem, a.positions) == (St.OK, TEST, None, ())
    assert (a.wallet, a.available, a.unrealized) == (D("1000"), D("968.65"), D("-3.64"))
    assert (a.hedge_mode, a.multi_assets, a.other_assets, a.read_at) == (False, False, (), T0)
    assert v.last_read_at == T0


def test_long_with_full_stop():
    p = only(holding(algo()))
    assert (p.symbol, p.side, p.qty, p.entry, p.mark) \
        == ("ETHUSDT", Side.LONG, D("0.364"), D("1550"), D("1540"))
    assert (p.liquidation, p.leverage, p.isolated, p.margin, p.margin_asset) \
        == (D("1469.75"), 18, True, D("31.35"), "USDT")
    assert (p.notional, p.unrealized) == (D("560.56"), D("-3.64"))
    (e,) = p.exits
    assert (e.kind, e.trigger, e.limit, e.qty, e.closes_all, e.counted, e.notes) \
        == (K.STOP, D("1500"), None, D("0.364"), False, True, ())
    assert (p.protection, p.covered, p.other_orders) == (Pr.FULL, D("0.364"), 0)


def test_short_with_full_stop():
    p = only(holding(algo(side="BUY", trigger="1600"), amt="-0.364", notional="-560.56",
                     liquidationPrice="1628.4"))
    assert (p.side, p.qty, p.notional, p.protection) \
        == (Side.SHORT, D("0.364"), D("560.56"), Pr.FULL)


def test_cheap_coin_one_unit_leverage_one():
    x = holding(algo(symbol="XUSDT", trigger="0.00000900", quantity="1"), symbol="XUSDT", amt="1",
                entryPrice="0.00001234", markPrice="0.00001200", liquidationPrice="0.00000800",
                isolatedWallet="0.00001234", notional="0.000012")
    x.margin["leverage"] = 1
    p = only(x)
    assert (p.qty, p.entry, p.liquidation, p.leverage) \
        == (D(1), D("0.00001234"), D("0.000008"), 1)
    assert p.exits[0].counted and p.protection is Pr.FULL
    x.algos[0]["triggerPrice"] = "0.00000700"
    assert only(x).exits[0].notes == (N.AFTER_LIQUIDATION,)


def test_position_without_any_order():
    p = only(holding())
    assert (p.protection, p.covered, p.exits) == (Pr.NONE, D(0), ())


@pytest.mark.parametrize("side,trigger,liq,counted", [
    ("SELL", "1469.76", "1469.75", True), ("SELL", "1469.75", "1469.75", False),
    ("SELL", "1400", "1469.75", False), ("SELL", "1400", "0", True),
    ("SELL", "1600", "1469.75", True),  # đã dời SL qua giá vào: vẫn là SL
    ("BUY", "1628.3", "1628.4", True), ("BUY", "1628.4", "1628.4", False),
    ("BUY", "1700", "1628.4", False), ("BUY", "1700", "0", True),
])
def test_stop_must_come_before_liquidation(side, trigger, liq, counted):
    p = only(holding(algo(side=side, trigger=trigger), liquidationPrice=liq,
                     amt="0.364" if side == "SELL" else "-0.364"))
    assert p.exits[0].counted is counted
    assert p.exits[0].notes == (() if counted else (N.AFTER_LIQUIDATION,))
    assert p.protection is (Pr.FULL if counted else Pr.NONE)
    assert (p.liquidation is None) == (liq == "0")


@pytest.mark.parametrize("quantities,covered,protection", [
    (["0.1"], "0.1", Pr.PARTIAL), (["0.1", "0.2"], "0.3", Pr.PARTIAL),
    (["0.1", "0.264"], "0.364", Pr.FULL), (["0.3", "0.3"], "0.364", Pr.FULL),
])
def test_stops_add_up(quantities, covered, protection):
    p = only(holding(*(algo(quantity=q) for q in quantities)))
    assert (p.covered, p.protection) == (D(covered), protection)


@pytest.mark.parametrize("quantity", ["0", "0.000", "", None, "abc"])
def test_close_all_ignores_quantity(quantity):
    # Chưa biết sàn trả gì ở ``quantity`` khi ``closePosition``: không được để số đó làm hỏng.
    p = only(holding(algo(closePosition=True, quantity=quantity, reduceOnly=False)))
    (e,) = p.exits
    assert (e.closes_all, e.qty, e.counted, e.notes) == (True, None, True, ())
    assert (p.covered, p.protection) == (D("0.364"), Pr.FULL)


@pytest.mark.parametrize("over,notes", [
    ({"order_type": "STOP", "price": "1495"}, (N.MAY_NOT_FILL,)),
    ({"reduceOnly": False}, (N.CAN_OPEN_NEW,)), ({"priceProtect": True}, (N.PRICE_PROTECT,)),
    ({"order_type": "STOP", "price": "1495", "reduceOnly": False, "priceProtect": True},
     (N.MAY_NOT_FILL, N.CAN_OPEN_NEW, N.PRICE_PROTECT)),
])
def test_weak_stop_counts_but_says_so(over, notes):
    p = only(holding(algo(**over)))
    assert (p.exits[0].counted, p.exits[0].notes, p.protection) == (True, notes, Pr.FULL)
    assert p.exits[0].limit == (D("1495") if "order_type" in over else None)


@pytest.mark.parametrize("over,kind,notes", [
    ({"order_type": "TAKE_PROFIT_MARKET", "trigger": "1700"}, K.TAKE_PROFIT, ()),
    ({"order_type": "TAKE_PROFIT", "trigger": "1400", "price": "1399"}, K.TAKE_PROFIT,
     (N.MAY_NOT_FILL,)),
    ({"order_type": "TRAILING_STOP_MARKET", "trigger": "0"}, K.TRAILING, ()),
    ({"order_type": "TWAP", "trigger": "0"}, K.OTHER, ()),
    ({"algoStatus": "TRIGGERING"}, K.STOP, (N.NOT_ACTIVE,)),
    ({"algoStatus": "CANCELED", "trigger": "1400"}, K.STOP,
     (N.NOT_ACTIVE, N.AFTER_LIQUIDATION)),
])
def test_not_a_stop(over, kind, notes):
    p = only(holding(algo(**over)))
    (e,) = p.exits
    assert (e.kind, e.counted, e.notes, p.protection) == (kind, False, notes, Pr.NONE)


def test_orders_that_do_not_close_this_position():
    p = only(holding(algo(side="BUY", trigger="1600"), algo(positionSide="LONG"),
                     orders=[order(), order(side="SELL", positionSide="SHORT")]))
    assert (p.exits, p.other_orders, p.protection) == ((), 4, Pr.NONE)


def test_plain_order_list_is_read_too():
    p = only(holding(orders=[
        order("STOP_MARKET", side="SELL", stopPrice="1500", origQty="0.2", reduceOnly=True),
        order("LIMIT", side="SELL", price="1700", origQty="0.1", reduceOnly=True)]))
    stop, limit = p.exits
    assert (stop.kind, stop.trigger, stop.qty, stop.counted) == (K.STOP, D(1500), D("0.2"), True)
    # SL giới hạn đã kích hoạt mà chưa khớp trông như lệnh này: không được coi là đang bảo vệ.
    assert (limit.kind, limit.limit, limit.qty, limit.counted) \
        == (K.LIMIT, D(1700), D("0.1"), False)
    assert (stop.closes_all, limit.closes_all) == (False, False)
    assert (p.covered, p.protection) == (D("0.2"), Pr.PARTIAL)


def test_cross_margin():
    x = holding(algo(), isolatedWallet="0", isolatedMargin="0")
    x.margin |= {"marginType": "CROSSED", "leverage": 20}
    p = only(x)
    assert (p.isolated, p.margin, p.leverage) == (False, None, 20)


def test_hedge_mode_keeps_both_sides_apart():
    x = Exchange()
    x.config |= {"dualSidePosition": True, "multiAssetsMargin": True}
    x.risks = [risk(side="LONG"), risk(side="SHORT", amt="-0.2", liquidationPrice="1628")]
    x.algos = [algo(positionSide="LONG", reduceOnly=False)]
    v = read(x)
    long, short = v.account.positions
    assert (v.account.hedge_mode, v.account.multi_assets) == (True, True)
    assert (long.side, long.protection, long.other_orders) == (Side.LONG, Pr.FULL, 0)
    assert long.exits[0].notes == ()  # ở chế độ này sàn không cho đặt chỉ-giảm, không phải điểm yếu
    assert (short.side, short.protection, short.other_orders) == (Side.SHORT, Pr.NONE, 1)


def test_any_symbol_and_other_assets():
    x = Exchange()
    x.assets.append({"asset": "BNB", "walletBalance": "0.5"})
    x.assets.append({"asset": "USDC", "walletBalance": "0.00000000"})
    x.risks = [risk("币安人生USDT"), risk("BTCUSDT_270326"), risk("ETHUSDC", marginAsset="USDC"),
               risk("SOLUSDT", amt="0.000")]  # chỉ có lệnh chờ, chưa có vị thế
    x.algos = [algo(symbol="BTCUSDT_270326")]
    v = read(x)
    assert [(p.symbol, p.protection) for p in v.account.positions] == [
        ("币安人生USDT", Pr.NONE), ("BTCUSDT_270326", Pr.FULL), ("ETHUSDC", Pr.NONE)]
    assert v.account.positions[2].margin_asset == "USDC"
    assert [(b.asset, b.wallet) for b in v.account.other_assets] == [("BNB", D("0.5"))]
    assert "/fapi/v1/openAlgoOrders" in x.calls and x.calls.count("/fapi/v1/openAlgoOrders") == 3


# --- rỗng, lệch, số lạ -------------------------------------------------------------------------

def test_nothing_at_all_is_not_called_no_position():
    x = Exchange()
    for assets in ([], [{"asset": "USDT", "walletBalance": "0.00000000", "availableBalance": "0",
                         "unrealizedProfit": "0"}]):
        x.assets = assets
        v = read(x)
        assert v.status is St.EMPTY and v.account is not None
    x.assets = [{"asset": "BNB", "walletBalance": "0.1"}]
    v = read(x)
    assert v.status is St.OK  # có tiền thì khóa đọc được thật
    assert (v.account.wallet, v.account.available, v.account.unrealized) == (0, 0, 0)


@pytest.mark.parametrize("account_positions,used", [
    ([], None), ([{"symbol": "ETHUSDT", "positionSide": "BOTH", "positionAmt": "0.3"}], None),
    ([{"symbol": "ETHUSDT", "positionSide": "BOTH", "positionAmt": "-0.364"}], None),
    ([{"symbol": "BTCUSDT", "positionSide": "BOTH", "positionAmt": "0.364"}], None),
])
def test_two_sources_disagree(account_positions, used):
    x = holding(algo())
    x.account_positions = account_positions
    v = read(x)
    assert (v.status, v.problem, v.account) == (St.UNREADABLE, P.MISMATCH, None)
    assert x.calls.count("/fapi/v3/account") == 2  # đã đọc lại một lần
    assert "/fapi/v1/openOrders" not in x.calls


def test_empty_lists_but_margin_in_use():
    x = Exchange()
    x.used_margin = "31.14"
    assert read(x).problem is P.MISMATCH
    x = holding(algo(), marginAsset="USDC")  # số tổng chỉ tính USDT: 0 là bình thường
    x.used_margin = "0.00000000"
    assert read(x).status is St.OK


def test_order_filled_between_two_calls_is_read_again():
    x = holding(algo())
    x.account_positions = []

    def settle():
        if x.calls.count("/fapi/v3/account") == 2:
            x.account_positions = None

    x.answers["/fapi/v3/account"] = settle
    v = read(x)
    assert v.status is St.OK and len(v.account.positions) == 1
    assert v.account.read_at == T0 + timedelta(seconds=1)  # giờ của lần đọc lại


BAD_NUMBERS = [None, 1.5, 0, "", "abc", "NaN", "Infinity", "1_000", " 1", "1e999", True]


@pytest.mark.parametrize("name", ["positionAmt", "entryPrice", "markPrice", "liquidationPrice",
                                  "isolatedWallet", "notional", "unRealizedProfit"])
@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_strange_number_in_position_drops_the_whole_read(name, bad):
    x = holding(algo(), **{name: bad})
    x.account_positions = [{"symbol": "ETHUSDT", "positionSide": "BOTH", "positionAmt": "0.364"}]
    v = read(x)
    assert (v.status, v.problem, v.detail, v.account) == (St.UNREADABLE, P.BAD_DATA, name, None)


@pytest.mark.parametrize("over,detail", [
    ({"entryPrice": "0"}, "entryPrice"), ({"markPrice": "-1"}, "markPrice"),
    ({"isolatedWallet": "0"}, "isolatedWallet"), ({"marginAsset": ""}, "marginAsset"),
    ({"side": "LONG", "amt": "-0.364"}, "positionSide"), ({"side": "NET"}, "positionSide"),
])
def test_impossible_position(over, detail):
    v = read(holding(algo(), **over))
    assert (v.problem, v.detail) == (P.BAD_DATA, detail)


@pytest.mark.parametrize("over,detail", [
    ({"trigger": "0"}, "triggerPrice"), ({"quantity": "0"}, "quantity"),
    ({"quantity": None}, "quantity"), ({"closePosition": "false"}, "closePosition"),
    ({"reduceOnly": None}, "reduceOnly"), ({"priceProtect": 0}, "priceProtect"),
    ({"algoStatus": None}, "algoStatus"), ({"orderType": None}, "orderType"),
    ({"side": None}, "side"), ({"positionSide": None}, "positionSide"),
    ({"order_type": "STOP", "price": "0"}, "price"),
])
def test_strange_stop_drops_the_whole_read(over, detail):
    v = read(holding(algo(**over)))
    assert (v.status, v.problem, v.detail) == (St.UNREADABLE, P.BAD_DATA, detail)


@pytest.mark.parametrize("change,detail", [
    (lambda x: x.margin.update(marginType="PORTFOLIO"), "marginType"),
    (lambda x: x.margin.update(symbol="BTCUSDT"), "marginType"),
    (lambda x: x.margin.update(leverage="18"), "leverage"),
    (lambda x: x.margin.update(leverage=0), "leverage"),
    (lambda x: x.margin.update(leverage=True), "leverage"),
    (lambda x: x.config.update(dualSidePosition=None), "dualSidePosition"),
    (lambda x: x.config.pop("multiAssetsMargin"), "multiAssetsMargin"),
    (lambda x: x.assets[0].pop("availableBalance"), "availableBalance"),
    (lambda x: x.assets.append(x.assets[0]), "assets"),
    (lambda x: setattr(x, "assets", None), "assets"),
    (lambda x: x.risks.append(x.risks[0]), "positions"),
    (lambda x: x.risks.append("x"), "positions"),
    (lambda x: setattr(x, "used_margin", "?"), "totalPositionInitialMargin"),
    (lambda x: x.answers.update({"/fapi/v1/openOrders": httpx.Response(200, json=["x"])}),
     "openOrders"),
    (lambda x: x.answers.update({"/fapi/v1/openAlgoOrders": httpx.Response(200, json=[
        algo(symbol="BTCUSDT")])}), "symbol"),
])
def test_strange_answer_drops_the_whole_read(change, detail):
    x = holding(algo())
    x.account_positions = [{"symbol": "ETHUSDT", "positionSide": "BOTH", "positionAmt": "0.364"}]
    change(x)
    v = read(x)
    assert (v.status, v.problem, v.detail, v.account) \
        == (St.UNREADABLE, P.BAD_DATA, detail, None)


# --- nhịp đọc, lỗi, hết hạn ------------------------------------------------------------------

def test_pending_then_fresh_then_late():
    x = holding(algo())
    f = x.feed()
    assert (f.view().status, f.view().problem) == (St.PENDING, None)
    assert f.run_once() == 10
    x.later(60)
    assert f.view().status is St.OK
    x.later(0.001)
    v = f.view()
    assert (v.status, v.problem, v.account, v.last_read_at) == (St.UNREADABLE, P.LATE, None, T0)
    x.now = T0 - timedelta(seconds=1)  # đồng hồ máy chạy lùi
    assert f.view().account is None


def test_short_failure_keeps_recent_numbers_long_one_hides_them():
    x = holding(algo())
    f = x.feed()
    f.run_once()
    x.answers["/fapi/v3/account"] = httpx.ConnectError("x")
    waits = []
    for _ in range(5):
        x.later(1)
        waits.append(f.run_once())
    v = f.view()
    assert waits == [10, 20, 40, 60, 60]
    assert (v.status, v.problem, v.account is not None) == (St.OK, P.NETWORK, True)
    x.later(60)
    v = f.view()
    assert (v.status, v.problem, v.account, v.last_read_at) == (St.UNREADABLE, P.NETWORK, None, T0)
    x.answers.clear()
    assert f.run_once() == 10
    assert (f.view().status, f.view().problem) == (St.OK, None)
    x.answers["/fapi/v3/account"] = httpx.ReadTimeout("x")
    assert f.run_once() == 10  # đọc được một lần thì đếm lại từ đầu


@pytest.mark.parametrize("answer,problem,wait", [
    (error(401, -2015), P.KEY_REJECTED, 300), (error(401, -2014), P.KEY_REJECTED, 300),
    (error(400, -1022), P.KEY_REJECTED, 300), (error(400, -1021), P.CLOCK, 10),
    (error(503), P.NETWORK, 10), (error(500), P.NETWORK, 10),
    (error(403), P.OTHER, 10), (error(400, -9999), P.OTHER, 10),
    (httpx.ReadTimeout("x"), P.NETWORK, 10), (error(429), P.BUSY, 10),
    (httpx.Response(200, json=[]), P.BAD_DATA, 10),
    (httpx.Response(200, text="<html>"), P.OTHER, 10), (RuntimeError("bí mật"), P.OTHER, 10),
])
@pytest.mark.parametrize("path", ["/fapi/v3/account", "/fapi/v1/accountConfig"])
def test_each_failure_has_a_reason(answer, problem, wait, path):
    x = holding(algo())
    x.answers[path] = answer
    f = x.feed()
    assert f.run_once() == wait
    v = f.view()
    assert (v.status, v.problem, v.account) == (St.UNREADABLE, problem, None)
    assert "bí mật" not in v.model_dump_json()


def test_failure_on_the_stop_list_hides_everything():
    # Thiếu danh sách SL mà vẫn hiện vị thế thì trông như "không có SL".
    for path in ("/fapi/v1/openAlgoOrders", "/fapi/v1/openOrders", "/fapi/v1/symbolConfig"):
        x = holding(algo())
        x.answers[path] = error(500)
        assert read(x).account is None


def test_429_backs_off_and_418_stops_for_good():
    x = holding(algo())
    x.answers["/fapi/v3/account"] = error(429)
    f = x.feed()
    f.run_once()
    sent = len(x.calls)
    x.later(30)
    f.run_once()
    assert len(x.calls) == sent and f.view().problem is P.BUSY  # không gửi thêm gì
    x.answers["/fapi/v3/account"] = error(418)
    x.later(60)
    f.run_once()
    sent = len(x.calls)
    x.later(3600)
    f.run_once()
    assert len(x.calls) == sent and f.view().problem is P.IP_BANNED and x.guards[0].banned


def test_clock_is_measured_before_signing_and_again_when_old_or_rejected():
    x = Exchange()
    f = x.feed()
    f.run_once()
    assert x.calls[0] == "/fapi/v1/time" and x.calls.count("/fapi/v1/time") == 1
    x.later(299)
    f.run_once()
    assert x.calls.count("/fapi/v1/time") == 1
    x.later(1)
    f.run_once()
    assert x.calls.count("/fapi/v1/time") == 2
    x.answers["/fapi/v1/time"] = lambda: httpx.Response(
        200, json={"serverTime": int(x.now.timestamp() * 1000) + 1500})
    x.later(300)
    f.run_once()
    v = f.view()
    assert (v.problem, v.detail) == (P.CLOCK, "CLOCK_SKEW_TOO_HIGH")
    x.answers.clear()
    f.run_once()
    assert f.view().status is St.OK


def test_many_positions_are_read_less_often_then_refused():
    x = Exchange()
    x.risks = [risk(f"C{i}USDT") for i in range(MAX_SYMBOLS)]
    f = x.feed()
    assert f.run_once() == (weight(MAX_SYMBOLS) + 30) * 60 / 330  # 30: lịch sử lãi lỗ
    assert weight(MAX_SYMBOLS) == 225 and 225 * 60 / 330 < 60  # chậm hơn 1 phút là số đã cũ
    assert f.view().status is St.OK
    x.risks.append(risk("NUAUSDT"))
    f.run_once()
    assert f.view().problem is P.TOO_MANY
    assert (weight(0), weight(1), weight(5)) == (15, 22, 50)


# --- quyền khóa trên sàn thật ----------------------------------------------------------------

def test_mainnet_checks_the_key_first_then_every_hour():
    x = holding(algo())
    x.key["enableFutures"] = True
    f = x.feed(MAIN)
    f.run_once()
    v = f.view()
    assert (v.status, v.env, v.key_warnings, v.key_checked_at) \
        == (St.OK, MAIN, ("ENABLEFUTURES_ON",), T0)
    sapi = "/sapi/v1/account/apiRestrictions"
    assert x.calls.index(sapi) < x.calls.index("/fapi/v1/accountConfig")
    x.later(3599)
    f.run_once()
    assert x.calls.count(sapi) == 1
    x.later(1)
    f.run_once()
    assert x.calls.count(sapi) == 2


def test_unsafe_key_is_never_used_to_read():
    x = holding(algo())
    x.key["enableWithdrawals"] = True
    f = x.feed(MAIN)
    assert f.run_once() == 300
    v = f.view()
    assert (v.status, v.key_reasons, v.account) \
        == (St.KEY_UNSAFE, ("ENABLEWITHDRAWALS_ON",), None)
    assert not [c for c in x.calls if c.startswith("/fapi/v3") or "open" in c]
    x.key["enableWithdrawals"] = False
    x.later(300)
    assert f.run_once() == 10 and f.view().status is St.OK


def test_key_turned_unsafe_drops_numbers_at_once():
    x = holding(algo())
    f = x.feed(MAIN)
    f.run_once()
    x.key["ipRestrict"] = False
    x.later(3600)
    f.run_once()
    assert (f.view().status, f.view().account) == (St.KEY_UNSAFE, None)
    # Lần kiểm sau không hỏi được: vẫn coi là khóa không an toàn.
    x.answers["/sapi/v1/account/apiRestrictions"] = error(500)
    x.later(300)
    f.run_once()
    assert f.view().status is St.KEY_UNSAFE


def test_key_check_unanswered_first_blocks_later_does_not():
    x = holding(algo())
    x.answers["/sapi/v1/account/apiRestrictions"] = error(500)
    f = x.feed(MAIN)
    assert f.run_once() == 10
    v = f.view()
    assert (v.status, v.problem, v.key_checked_at) == (St.UNREADABLE, P.KEY_UNKNOWN, None)
    assert "/fapi/v3/account" not in x.calls
    x.answers.clear()
    assert f.run_once() == 10 and f.view().status is St.OK  # hỏi lại ngay ở lượt sau
    x.answers["/sapi/v1/account/apiRestrictions"] = error(500)
    x.later(3600)
    f.run_once()
    n = len([c for c in x.calls if c.startswith("/sapi")])
    x.later(10)
    f.run_once()
    assert len([c for c in x.calls if c.startswith("/sapi")]) == n  # 5 phút nữa mới hỏi lại
    assert (f.view().status, f.view().key_checked_at) == (St.OK, T0)


def test_key_missing_a_permission_field_blocks():
    x = holding(algo())
    del x.key["ipRestrict"]
    v = read(x, MAIN)
    assert (v.status, v.problem, v.detail) == (St.UNREADABLE, P.KEY_UNKNOWN, "IPRESTRICT_MISSING")


@pytest.mark.parametrize("answer,problem,wait", [
    (error(401, -2015), P.KEY_REJECTED, 300), (error(418), P.IP_BANNED, 10)])
def test_key_check_refused(answer, problem, wait):
    x = holding(algo())
    x.answers["/sapi/v1/account/apiRestrictions"] = answer
    f = x.feed(MAIN)
    assert f.run_once() == wait and f.view().problem is problem


def test_mainnet_without_key_check_is_impossible():
    x = Exchange()
    f = x.feed()
    with pytest.raises(ValueError):
        feed_mod.AccountFeed(MAIN, KEYS, f._fapi, None)


@pytest.mark.parametrize("benv", [TEST, MAIN])
@pytest.mark.parametrize("aenv", [TEST, MAIN, None])
def test_wiring_shares_one_guard_per_host(benv, aenv, sqlite_file_repo):
    # 418 ở bất kỳ phần nào cũng phải chặn mọi phần hỏi cùng địa chỉ.
    safety = SafetySupervisor(sqlite_file_repo, "safety-1")
    cfg = AccountConfig(AccountSetup.READY, aenv, KEYS) if aenv else AccountConfig(AccountSetup.OFF)
    m = build_monitors({}, benv, safety, timedelta(seconds=1), sqlite_file_repo, cfg)
    if aenv is None:
        assert m.account is None and m.announcements is None
        return
    fapi, sapi = m.account._fapi, m.account._sapi
    assert (fapi.base_url, m.account._env) == (endpoints_for(aenv).futures_rest, aenv)
    by_host = {c.base_url: c.guard for c in (m.clock._fapi, m.candles._source,
                                             *m.rules._sources.values())}
    assert by_host.get(fapi.base_url, fapi.guard) is fapi.guard
    assert len({g for g in (*by_host.values(), fapi.guard)}) == len({*by_host, fapi.base_url})
    assert fapi.guard in m.guards and len(set(m.guards)) == len(m.guards)
    if aenv is MAIN:
        assert sapi.base_url == "https://api.binance.com" and sapi.guard in m.guards
        assert sapi.guard is not fapi.guard and sapi.server_clock is fapi.server_clock
        listen = m.announcements._listen
        assert listen.args == ("wss://api.binance.com", KEYS.api_key, KEYS.api_secret)
        assert listen.keywords["guard"] is sapi.guard
        assert listen.keywords["clock"] is m.announcements._sync.__self__.server_clock
        assert m.announcements._sync.__self__.guard is fapi.guard
    else:
        assert sapi is None and m.announcements is None  # sàn thử nghiệm không có kênh này
    fapi.guard.after_response(418, {})
    assert safety.last().reason_code == "IP_BANNED"


def test_announcements_wait_for_a_safe_key(sqlite_file_repo):
    safety = SafetySupervisor(sqlite_file_repo, "safety-1")
    m = build_monitors({}, TEST, safety, timedelta(seconds=1), sqlite_file_repo,
                       AccountConfig(AccountSetup.READY, MAIN, KEYS))
    assert m.announcements._allowed() is False  # chưa kiểm khóa
    x = holding(algo())
    f = x.feed(MAIN)
    m.account.view = lambda: (f.run_once(), f.view())[1]
    assert m.announcements._allowed() is True
    x.key["ipRestrict"] = False
    x.now += timedelta(hours=2)
    assert m.announcements._allowed() is False


# --- log, luồng nền, API ---------------------------------------------------------------------

def test_logs_have_no_key_no_money_and_no_repeats(restore_logging):
    out = io.StringIO()
    configure_logging("DEBUG", out)
    x = holding(algo())
    f = x.feed(MAIN)
    f.run_once()
    x.answers["/fapi/v3/account"] = error(401, -2015)
    for _ in range(3):
        f.run_once()
    x.answers.clear()
    f.run_once()
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    ours = [r for r in lines if r["logger"] == "crypto_trading.account"]
    assert [(r["level"], r.get("problem")) for r in ours] \
        == [("WARNING", "KEY_REJECTED"), ("INFO", None)]
    assert any("/fapi/v1/openAlgoOrders" in r["msg"] for r in lines)  # mức DEBUG vẫn thấy đường gọi
    for secret in ("KKKK", "SSSS", "signature", "1000.0", "0.364", "1.2.3.4"):
        assert secret not in out.getvalue()


def test_unsafe_key_is_logged_once(caplog):
    x = holding(algo())
    x.key["ipRestrict"] = False
    f = x.feed(MAIN)
    for _ in range(3):
        f.run_once()
        x.later(300)
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert [r.reasons for r in errors] == [["IPRESTRICT_OFF"]]


def test_unexpected_error_is_only_a_type_name():
    assert classify(KeyError("bí mật")) == (P.OTHER, "KeyError")


def test_thread_starts_once_reads_and_stops():
    import time
    x = holding(algo())
    f = x.feed()
    f.start()
    thread = f._thread
    f.start()
    assert f._thread is thread
    deadline = time.monotonic() + 5
    while f.view().status is St.PENDING and time.monotonic() < deadline:
        time.sleep(0.01)
    assert f.view().status is St.OK
    f.stop()
    assert not thread.is_alive() and f._fapi._http.is_closed


# --- ct-account check --------------------------------------------------------------------------

def check(x: Exchange, cfg=None, env=TEST):
    out = io.StringIO()
    code = account_check.run_check(cfg or AccountConfig(AccountSetup.READY, env, KEYS), out,
                                   transport=httpx.MockTransport(x), clock=x.clock, pause=x.later)
    text = out.getvalue()
    assert "KKKK" not in text and "SSSS" not in text
    return code, text


@pytest.mark.parametrize(("value", "text"), [
    ("0.00000000", "0"), ("0", "0"), ("-0.00000001", "-0.00000001"), ("5000.00000000", "5000"),
    ("100", "100"), ("1E+3", "1000"), ("39254.14147943", "39254.14147943"), ("-3.6400", "-3.64"),
])
def test_check_prints_plain_numbers(value, text):
    # Gặp thật trên Testnet 23/12: lãi lỗ bằng 0 in ra "0E-8".
    assert account_check.plain(D(value)) == text
    assert account_check.plain(None) == "không có"


def recorded(*exits) -> Exchange:
    x = Exchange()
    x.risks, x.algos, x.margin["leverage"] = [recorded_short()], list(exits), 10
    return x


def test_recorded_testnet_position_with_stop():
    x = recorded(recorded_exit("STOP_MARKET", "47750.0"))
    p = only(x)
    assert (p.side, p.qty, p.leverage, p.margin) \
        == (Side.SHORT, D("0.8306"), 10, D("3896.62169619"))
    assert (p.protection, p.covered, p.exits[0].kind, p.exits[0].closes_all) \
        == (Pr.FULL, D("0.8306"), K.STOP, False)
    # Tính tay: (3896,62169619 + 0,8306 × 46819,31194317) / (0,8306 × 1,004) = 51.305,42.
    assert "bot tính 51305.42, sàn 51305.42385741, lệch 0.000 %" in check(x)[1]


def test_recorded_testnet_take_profit_is_not_a_stop():
    # Gặp thật 23/12: người dùng tưởng lệnh chốt lời dưới giá vào là SL của lệnh bán.
    p = only(recorded(recorded_exit("TAKE_PROFIT_MARKET", "46600.0")))
    assert (p.protection, p.covered, p.exits[0].kind) == (Pr.NONE, D(0), K.TAKE_PROFIT)


def test_stop_from_the_site_does_not_grow_with_the_position():
    # SL đặt từ trang có khối lượng cố định: vào thêm lệnh thì phần thêm không có SL.
    x = recorded(recorded_exit("STOP_MARKET", "47750.0"))
    x.risks[0]["positionAmt"] = "-1.0000"
    p = only(x)
    assert (p.protection, p.covered) == (Pr.PARTIAL, D("0.8306"))


def test_check_prints_what_to_compare_with_the_app():
    x = holding(algo(), algo(closePosition=True, quantity="0", algoId=99887766))
    code, text = check(x)
    assert code == 0 and "TESTNET, tiền thử" in text and "Số dư USDT: 1000 ·" in text
    assert "ETHUSDT LONG 0.364 · vào 1550 ·" in text and "x18 isolated" in text
    # Tính tay: (0,364 × 1550 − 31,35) / (0,364 × 0,996) = 1.469,75.
    assert "bot tính 1469.75, sàn 1469.75, lệch 0.000 %" in text and "SL trên sàn che hết" in text
    assert "orderType=STOP_MARKET" in text and "closePosition=True" in text
    assert "99887766" not in text  # không in mã lệnh


@pytest.mark.parametrize("change,code,words", [
    (lambda x: x.risks.clear(), 0, "Không có vị thế nào."),
    (lambda x: x.algos.clear(), 0, "KHÔNG có SL trên sàn"),
    (lambda x: x.answers.update({"/fapi/v3/account": error(401, -2015)}), 1,
     "CHƯA ĐỌC ĐƯỢC: KEY_REJECTED"),
    (lambda x: x.risks.__setitem__(0, risk("SOLUSDT")), 0,
     "Thanh lý: sàn 1469.75 (bot không so được"),
    (lambda x: x.risks.__setitem__(0, risk("SOLUSDT", liquidationPrice="0")), 0,
     "Thanh lý: sàn không có (bot không so được"),
    (lambda x: x.config.update(dualSidePosition=True), 0, "HAI CHIỀU"),
])
def test_check_other_answers(change, code, words):
    x = holding(algo())
    change(x)
    got, text = check(x)
    assert got == code and words in text


def test_check_on_the_real_exchange_and_bad_config(capsys):
    x = holding(algo())
    x.key["enableFutures"] = True
    code, text = check(x, env=MAIN)
    assert code == 0 and "THẬT (MAINNET)" in text and "ENABLEFUTURES_ON" in text
    x.key["ipRestrict"] = False
    code, text = check(x, env=MAIN)
    assert code == 1 and "KHÔNG ĐỌC" in text and "IPRESTRICT_OFF" in text and "1000" not in text
    code, text = check(x, AccountConfig(AccountSetup.BAD_KEY))
    assert code == 2 and "BAD_KEY" in text
    assert account_check.main(["check"], {}) == 2 and "OFF" in capsys.readouterr().out
    assert account_check.main([]) == account_check.main(["gui-lenh"]) == 2
    assert account_check.main(["news"], {}) == 2 and "OFF" in capsys.readouterr().out


# --- thử kênh thông báo của Binance (ING-11) -----------------------------------------------------

def news(heard=None, *, env=MAIN, x=None, items=(), setup=AccountSetup.READY, state=None, **kw):
    x, calls, out = x or Exchange(), [], io.StringIO()

    def listen(url, key, secret, *, clock, guard, seconds, on_news, beat):
        calls.append((url, key.reveal(), secret.reveal(), clock.status(), seconds))
        for n in items:
            on_news(n)
        assert state is None or beat(state) is True
        if isinstance(heard, Exception):
            raise heard
        return heard
    cfg = AccountConfig(setup, env, KEYS) if setup is AccountSetup.READY else AccountConfig(setup)
    code = account_check.run_news(cfg, out, transport=httpx.MockTransport(x), clock=x.clock,
                                  listen=listen, **kw)
    text = out.getvalue()
    assert "KKKK" not in text and "SSSS" not in text
    return code, text, calls, x


def test_news_channel_works():
    item = Announcement(157, "Maintenance Updates", 1753257631403, "Futures Maintenance", "...")
    code, text, calls, x = news(Heard(True, 2, 1, ("tin lạ",)), items=[item])
    assert code == 0 and calls == [("wss://api.binance.com", KEYS.api_key.reveal(),
                                    KEYS.api_secret.reveal(), "OK", 40.0)]
    assert "đáp lại 2 lần" in text and "Sàn xác nhận đã đăng ký." in text
    assert text.count("NHẬN ĐƯỢC [157 Maintenance Updates] Futures Maintenance\n") == 1
    assert "tin lạ" in text and "đợi 40 giây" in text
    assert x.calls == ["/fapi/v1/time"]  # chỉ đo giờ, không đọc tài khoản


@pytest.mark.parametrize(("heard", "code"), [
    (Heard(), 1), (Heard(pongs=1), 0), (Heard(confirmed=True), 0), (Heard(other=("x",)), 1)])
def test_news_channel_needs_proof_of_life(heard, code):
    got = news(heard)
    assert got[0] == code and ("không gửi lời xác nhận" in got[1]) is not heard.confirmed


def test_news_channel_lost_after_hours_keeps_what_was_heard():
    item = Announcement(161, "Delisting", 1753257631403, "Notice of...", "")
    lost = AnnouncementError("ConnectionClosedError")
    code, text, calls, _ = news(lost, items=[item], state=Heard(pongs=9), seconds=43200)
    assert code == 0 and "đợi 720 phút" in text and calls[0][4] == 43200 and len(calls) == 1
    assert "MẤT KẾT NỐI: ConnectionClosedError. Đã nhận 1 thông báo." in text
    code, text, *_ = news(lost, state=Heard(pongs=1))
    assert code == 1 and "Đã nhận 0 thông báo" in text and "KHÔNG NGHE ĐƯỢC" not in text


def test_news_channel_refused_is_tried_once():
    code, text, calls, _ = news(AnnouncementError("HTTP_401_-2015"))
    assert code == 1 and "KHÔNG NGHE ĐƯỢC: HTTP_401_-2015" in text and len(calls) == 1


def test_news_channel_repeats_what_the_exchange_said():
    said = '{"type":"COMMAND","data":"Invalid Api-Key ID.","subType":"REGISTER"}'
    code, text, *_ = news(AnnouncementError("ConnectionClosedOK", (said,)))
    assert code == 1 and "KHÔNG NGHE ĐƯỢC: ConnectionClosedOK" in text
    assert f"sàn nói: {said}" in text


def test_news_channel_is_not_opened_when_the_exchange_does_not_answer():
    """Không đo được giờ thì chữ ký có thể sai: không nối, và không vỡ ra ngoài."""
    x = Exchange()
    x.answers["/fapi/v1/time"] = httpx.ConnectError("mất mạng")
    code, text, calls, _ = news(Heard(pongs=9), x=x)
    assert code == 1 and "KHÔNG NGHE ĐƯỢC" in text and calls == []


def test_the_news_word_listens_and_does_not_read_the_account(monkeypatch):
    ran = []
    monkeypatch.setattr(account_check, "run_news",
                        lambda cfg, out, seconds: ran.append(seconds) or 0)
    monkeypatch.setattr(account_check, "run_check", lambda cfg, out: pytest.fail("đọc tài khoản"))
    monkeypatch.setattr(account_check, "configure_logging", lambda *a, **k: None)
    for args in (["news"], ["news", "1"], ["news", "720"], ["news", "1380"]):
        assert account_check.main(args, {}) == 0
    assert ran == [40, 60, 43200, 82800]
    for args in (["news", "0"], ["news", "1381"], ["news", "-5"], ["news", "2.5"], ["news", "²"],
                 ["news", "60", "60"], ["check", "60"], ["60"], []):
        assert account_check.main(args, {}) == 2
    assert len(ran) == 4


def test_news_channel_is_not_opened_without_a_real_key_or_a_good_clock():
    code, text, calls, x = news(Heard(pongs=9), env=TEST)
    assert code == 2 and "tài khoản thật" in text and calls == [] and x.calls == []
    assert news(Heard(pongs=9), setup=AccountSetup.NO_KEY)[0] == 2


def test_view_is_json_without_floats():
    data = json.loads(read(holding(algo())).model_dump_json())
    p = data["account"]["positions"][0]
    assert p["qty"] == "0.364" and p["entry"] == "1550.0" and data["account"]["wallet"] \
        == "1000.00000000"


# --- funding của cặp đang giữ (MAN-04) -----------------------------------------------------------

def funding_calls(x):
    return x.calls.count("/fapi/v1/premiumIndex")


def test_funding_is_asked_every_five_minutes_only_for_held_pairs():
    x = Exchange()
    f = x.feed(MAIN)
    f.run_once()
    assert funding_calls(x) == 0 and f.funding("ETHUSDT") is None
    x.risks = [risk()]
    x.rate = "-0.00042000"
    f.run_once()
    got, at = f.funding("ETHUSDT")
    assert (got.rate, got.due_at, at) == (D("-0.00042"), T0 + timedelta(hours=8), x.now)
    for _ in range(29):
        x.later(10)
        f.run_once()
    assert funding_calls(x) == 1
    x.later(10)
    f.run_once()
    assert funding_calls(x) == 2
    x.risks = []
    f.run_once()
    assert f.funding("ETHUSDT") is None


def test_funding_is_asked_again_when_a_period_ends():
    x = holding()
    x.funding_due = T0 + timedelta(seconds=30)
    f = x.feed(MAIN)
    f.run_once()
    x.later(30)
    x.funding_due = T0 + timedelta(hours=8)
    f.run_once()
    assert funding_calls(x) == 2 and f.funding("ETHUSDT")[0].due_at == T0 + timedelta(hours=8)


@pytest.mark.parametrize("answer", [
    httpx.ConnectError("x"), httpx.Response(200, json=[]), httpx.Response(200, json={}),
    httpx.Response(200, json={"symbol": "BTCUSDT", "lastFundingRate": "0.1",
                              "nextFundingTime": 1}),
    httpx.Response(200, json={"symbol": "ETHUSDT", "lastFundingRate": None,
                              "nextFundingTime": 1}),
    httpx.Response(200, json={"symbol": "ETHUSDT", "lastFundingRate": "0.1",
                              "nextFundingTime": "1"}),
    *(httpx.Response(200, json={"symbol": "ETHUSDT", "lastFundingRate": "0.1",
                                "nextFundingTime": due}) for due in (True, -1, None))])
def test_broken_funding_does_not_break_the_account(answer):
    x = holding(algo())
    f = x.feed(MAIN)
    f.run_once()
    first = f.funding("ETHUSDT")
    x.answers["/fapi/v1/premiumIndex"] = answer
    x.later(300)
    f.run_once()
    assert f.view().status is St.OK and f.view().problem is None
    assert f.funding("ETHUSDT") == first  # số cũ còn dùng được một lúc
    n = funding_calls(x)
    x.later(30)
    f.run_once()
    assert funding_calls(x) == n  # không hỏi dồn
    x.later(571)
    f.run_once()
    assert f.funding("ETHUSDT") is None and f.view().status is St.OK


def test_quarterly_contract_has_no_funding():
    x = holding()
    x.funding_due = 0
    f = x.feed(MAIN)
    f.run_once()
    assert f.funding("ETHUSDT") == (None, x.now)


def test_429_on_funding_stops_asking_the_other_pairs():
    x = Exchange()
    x.risks = [risk(), risk("SOLUSDT", "1")]
    x.answers["/fapi/v1/premiumIndex"] = error(429, -1003)
    f = x.feed(MAIN)
    f.run_once()
    assert funding_calls(x) == 1 and f.view().status is St.OK
