"""EXE-03: giữ một lệnh an toàn khi rớt mạng, sập máy, DB hỏng, người khác chen vào."""

from __future__ import annotations

import random
import time
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest

from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.common.ids import new_id
from crypto_trading.contracts.execution import Step, TradeEvent
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.execution.keeper import (
    EVERY,
    FORCED,
    FUNDING_BUDGET,
    UNEXPLAINED,
    WHO_BUDGET,
    Why,
)
from crypto_trading.execution.trade import Trade
from crypto_trading.notify import texts
from tests.demo_exchange import DemoExchange, bad
from tests.keeper_rig import ALGO, KEYS, LOST, ORDER, Died, Rig

D = Decimal
PAUSED, HALTED = SafetyState.PAUSED, SafetyState.HALTED
S = Step
NO_NET = httpx.ConnectError("x")
READ_ORDER, READ_ALGO = ("GET", "/fapi/v1/order"), ("GET", "/fapi/v1/algoOrder")
OPEN_ALGO, HELD = ("GET", "/fapi/v1/openAlgoOrders"), ("GET", "/fapi/v3/positionRisk")


@pytest.fixture
def rig(sqlite_file_repo) -> Rig:
    return Rig(sqlite_file_repo)


def opened(rig: Rig, side: Side = Side.LONG, **over) -> Rig:
    got = rig.keeper.open(rig.plan(side, **over))
    assert got.ok, got
    return rig


# --- chạy bình thường ------------------------------------------------------------------------

@pytest.mark.parametrize(("side", "hit", "way"), [(Side.LONG, "1529", "SELL"),
                                                  (Side.SHORT, "1571", "BUY")])
def test_from_entry_to_stop(rig, side, hit, way):
    ex = opened(rig, side).ex
    assert rig.steps == [S.SEND, S.FILLED, S.STOP_SEND, S.STOP_LIVE]
    assert ex.margin == {"marginType": "ISOLATED", "leverage": 20}
    [sl] = ex.sent(*ALGO)
    assert (sl["side"], D(sl["triggerPrice"]), sl["closePosition"]) == (
        way, D(1530 if side is Side.LONG else 1570), "true")
    assert ex.worst_naked < 0.3
    rig.run(60)
    assert rig.steps[-1] is S.STOP_LIVE and len(ex.sent(*ALGO)) == 1  # yên thì không ghi gì thêm
    ex.go("ETHUSDT", hit)
    rig.run(12)
    end = rig.last
    # Mua 1.550,10 bán 1.528,90; bán 1.549,90 mua 1.571,10: đều lỗ 21,2 × 0,02.
    assert (end.step, end.reason, end.realized) == (S.CLOSED, "EXEC_STOP_HIT", D("-0.424"))
    assert (end.qty, end.entry) == (D("0.02"), D("1550.1" if side is Side.LONG else "1549.9"))
    assert ex.flat and rig.stopped is None
    assert len(rig.entries) == 1


def test_close_on_request_keeps_the_stop_until_the_exchange_confirms(rig):
    ex = opened(rig).ex
    ex.on_call = lambda m, p, q: (m, p) != ORDER or q["reduceOnly"] == "false" \
        or seen.append(ex.covered("ETHUSDT", rig.held))
    seen: list[bool] = []
    assert rig.keeper.close("TEST_CLOSE")
    assert seen == [True]
    assert (rig.last.reason, rig.last.realized) == ("TEST_CLOSE", D("-0.004"))
    assert ex.flat and rig.steps[-3:] == [S.MUST_CLOSE, S.CLOSE_SEND, S.CLOSED]
    assert not rig.keeper.close("TEST_CLOSE")  # không còn gì để đóng
    assert opened(rig).keeper.trade.end is None  # lệnh sau vào được


def test_nothing_to_close(rig):
    assert not rig.keeper.close("TEST_CLOSE") and not rig.ex.sent(*ORDER)


def test_the_record_is_written_before_the_order_goes_out(rig):
    at_send = []
    rig.ex.on_call = lambda m, p, q: (m, p) == ORDER and at_send.append(rig.steps)
    opened(rig)
    assert at_send == [[S.SEND]]


def test_the_gate_is_asked_right_before_sending(rig):
    log = []
    rig.allow = lambda s: log.append(f"cổng {s}") or True
    rig.ex.on_call = lambda m, p, q: log.append(f"{m} {p}")
    opened(rig)
    i = log.index("POST /fapi/v1/order")
    assert log[i - 1] == "cổng ETHUSDT"


def test_calm_ticks_are_slow_and_worried_ticks_are_fast(rig):
    assert rig.keeper.keep() == EVERY
    opened(rig)
    assert rig.keeper.keep() == EVERY
    rig.ex.algos[0]["algoStatus"] = "FINISHED"  # đã chạm mà vị thế còn
    assert rig.keeper.keep() == 1


# --- không được vào lệnh ---------------------------------------------------------------------

def _set(name, value):
    return lambda r: setattr(r.ex, name, value)


REFUSE = {
    "RULES-qty": ({"qty": D("0.0205")}, None),
    "RULES-stop": ({"stop": D("1530.005")}, None),
    "RULES-small": ({"qty": D("0.012")}, None),
    "RULES-big": ({"qty": D("99999999")}, None),
    "SYMBOL": ({"symbol": "BNBUSDT"}, None),
    "ACCOUNT_MODE-hedge": ({}, lambda r: r.ex.config.update(dualSidePosition=True)),
    "ACCOUNT_MODE-multi": ({}, lambda r: r.ex.config.update(multiAssetsMargin=True)),
    "ACCOUNT_MODE-missing": ({}, lambda r: r.ex.config.clear()),
    "POSITION_EXISTS": ({}, lambda r: r.ex.by_hand("BTCUSDT", "BUY", "0.001")),
    "ORDERS_EXIST-limit": ({}, lambda r: r.ex.limits.append({"symbol": "BTCUSDT"})),
    "ORDERS_EXIST-stop": ({}, lambda r: r.ex.algos.append(someones_stop())),
    "PRICE-ran": ({}, lambda r: r.ex.price.update(ETHUSDT=D("1553.01"))),
    "PRICE-past-stop": ({}, lambda r: r.ex.price.update(ETHUSDT=D("1530"))),
    "BLOCKED": ({}, lambda r: setattr(r, "allow", lambda s: False)),
    "TOO_LATE": ({"valid_until": DemoExchange().clock()}, None),
    "DB": ({}, lambda r: setattr(r, "db_down", True)),
    "EXCHANGE_NETWORK": ({}, lambda r: r.ex.fault[HELD].append(("drop", NO_NET))),
    "EXCHANGE_BAD_DATA_POSITIONAMT": ({}, lambda r: r.ex.fault[HELD].append(
        ("answer", httpx.Response(200, json=[{"symbol": "ETHUSDT"}])))),
}


def someones_stop(**over):
    return {"algoId": 5, "clientAlgoId": "cua-ban", "algoType": "CONDITIONAL",
            "orderType": "STOP_MARKET", "symbol": "ETHUSDT", "side": "SELL", "algoStatus": "NEW",
            "triggerPrice": "1500", "closePosition": True, "reduceOnly": True, "quantity": "0",
            "workingType": "MARK_PRICE", "priceProtect": False, "createTime": 1, "updateTime": 1,
            "actualOrderId": ""} | over


@pytest.mark.parametrize("name", REFUSE)
def test_refused_before_anything_is_sent(rig, name):
    over, before = REFUSE[name]
    if before:
        before(rig)
    sent = len(rig.ex.sent(*ORDER))
    got = rig.keeper.open(rig.plan(**over))
    assert not got.ok and got.reason.startswith(name.split("-")[0]), got
    rig.db_down = False
    assert len(rig.ex.sent(*ORDER)) == sent and rig.steps == []


def test_setup_must_read_back_right(rig):
    rig.ex.fault["GET", "/fapi/v1/symbolConfig"].append(("answer", httpx.Response(200, json=[
        {"symbol": "ETHUSDT", "marginType": "ISOLATED", "leverage": 125}])))
    assert rig.keeper.open(rig.plan()).reason == "SETUP" and not rig.entries
    # Câu trả lời lúc đặt bị mất cũng không sao, miễn đọc lại đúng.
    rig.ex.fault["POST", "/fapi/v1/leverage"].append(("lost", LOST))
    opened(rig)


def test_one_trade_at_a_time(rig):
    opened(rig)
    assert rig.keeper.open(rig.plan()).reason == "TRADE_OPEN"
    rig.boot()
    assert rig.keeper.open(rig.plan()).reason == "TRADE_OPEN"
    assert len(rig.entries) == 1


def test_the_same_trade_is_never_sent_twice(rig):
    plan = rig.plan()
    assert rig.keeper.open(plan).ok and rig.keeper.close("TEST_CLOSE")
    assert rig.keeper.open(plan).reason == "TRADE_OPEN" and len(rig.entries) == 1


def test_gate_closing_while_the_record_is_written(rig):
    answers = iter([True, False])
    rig.allow = lambda s: next(answers)
    assert rig.keeper.open(rig.plan()).reason == "TOO_LATE"
    assert not rig.entries and rig.steps == [S.SEND, S.NOT_FILLED]


def test_slow_database_makes_the_plan_expire(rig):
    begin = rig.store.begin
    rig.store.begin = lambda e: (begin(e), rig.ex.pause(61))
    assert rig.keeper.open(rig.plan()).reason == "TOO_LATE" and not rig.entries


def test_database_lost_right_after_the_record_was_written(rig):
    """Không biết đã ghi chưa → không gửi; nhịp sau đọc sổ thấy SEND thì hỏi sàn rồi khép lại."""
    begin = rig.store.begin

    def lost(e):
        begin(e)
        rig.db_down = True
        rig.store.latest()
    rig.store.begin = lost
    assert rig.keeper.open(rig.plan()).reason == "DB" and not rig.entries
    rig.db_down = False
    rig.settle()
    assert (rig.last.step, rig.last.reason) == (S.NOT_FILLED, "NOT_RECEIVED")
    assert not rig.entries


def test_machine_clock_off_blocks_entries_but_not_protection(rig):
    """Đồng hồ máy chậm 5 giây so với sàn: không vào lệnh mới, vẫn giữ và đóng được lệnh cũ."""
    opened(rig)
    real = rig.ex.ms
    rig.ex.ms = lambda: real() + 5000
    rig.ex.pause(61)
    rig.ex.algos[0]["algoStatus"] = "CANCELED"
    rig.settle()
    assert rig.ex.covered("ETHUSDT", rig.held) and rig.keeper.close("TEST_CLOSE")
    assert rig.keeper.open(rig.plan()).reason == "CLOCK" and len(rig.entries) == 1


# --- lệnh vào --------------------------------------------------------------------------------

def test_refused_entry_ends_the_trade(rig):
    rig.ex.fault[ORDER].append(("answer", bad(-2019)))
    got = rig.keeper.open(rig.plan())
    assert (got.ok, rig.last.step, rig.last.reason) == (False, S.NOT_FILLED, got.reason)
    assert rig.stopped is None and len(opened(rig).entries) == 2


def test_no_connection_means_no_order(rig):
    rig.ex.fault[ORDER].append(("drop", NO_NET))
    t = rig.ex.t
    assert not rig.keeper.open(rig.plan()).ok
    assert rig.last.step is S.NOT_FILLED and rig.ex.t - t < 2


@pytest.mark.parametrize("fault", [("lost", LOST), ("lost", httpx.Response(503, text="x")),
                                   ("lost", httpx.Response(200, text="{"))])
def test_lost_answer_is_asked_not_resent(rig, fault):
    rig.ex.fault[ORDER].append(fault)
    opened(rig)
    assert len(rig.entries) == 1 and rig.held == D("0.02") and rig.ex.worst_naked < 1


@pytest.mark.parametrize("fault", [("drop", LOST), ("answer", httpx.Response(503, text="x"))])
def test_absent_order_is_only_believed_after_it_can_no_longer_arrive(rig, fault):
    rig.ex.fault[ORDER].append(fault)
    t = rig.ex.t
    assert rig.keeper.open(rig.plan()).reason == "NOT_RECEIVED"
    assert len(rig.entries) == 1 and rig.ex.t - t >= 5


def test_long_outage_right_after_sending(rig):
    """Lệnh đã khớp nhưng mất mạng 5 phút: không kết luận gì, có mạng lại là đặt SL ngay."""
    ex = rig.ex
    ex.fault[ORDER].append(("lost", LOST))
    out = [True]

    def net(m, p, q):
        if out[0] and rig.entries and (m, p) != ORDER:
            raise NO_NET
    ex.on_call = net
    got = rig.keeper.open(rig.plan())
    assert (got.ok, got.reason) == (False, "PENDING") and rig.steps == [S.SEND]
    rig.run(300)
    assert rig.steps == [S.SEND] and rig.keeper.open(rig.plan()).reason == "TRADE_OPEN"
    out[0], ex.worst_naked, ex.naked_run = False, 0.0, 0.0
    rig.settle()
    assert ex.covered("ETHUSDT", rig.held) and ex.worst_naked < 2 and len(rig.entries) == 1


def test_order_that_arrives_after_all_is_closed(rig):
    rig.ex.fault[ORDER].append(("drop", LOST))
    plan = rig.plan()
    assert rig.keeper.open(plan).reason == "NOT_RECEIVED"
    rig.ex.book(Trade(plan).entry_id, "ETHUSDT", "BUY", plan.qty, False)
    rig.run(12)
    assert rig.ex.flat and rig.last.reason == Why.LATE_ENTRY
    assert rig.stopped == (PAUSED, Why.LATE_ENTRY)
    assert S.CLOSED in rig.steps and Trade.replay(rig.store.latest()).end is not None


def test_partial_fill_is_protected_and_closed_whole(rig):
    rig.ex.fill_ratio = D("0.55")
    opened(rig)
    assert rig.held == D("0.011") and rig.ex.covered("ETHUSDT", rig.held)
    rig.run(25)
    rig.ex.fill_ratio = D(1)
    assert rig.keeper.close("TEST_CLOSE") and rig.ex.flat and rig.last.qty == D("0.011")
    assert not rig.keeper.trade.incidents


def test_nothing_filled_at_all(rig):
    rig.ex.fill_ratio = D(0)
    assert rig.keeper.open(rig.plan()).reason == "EXPIRED"
    assert rig.steps == [S.SEND, S.NOT_FILLED] and not rig.ex.sent(*ALGO)


# --- SL --------------------------------------------------------------------------------------

def test_price_already_past_the_stop_closes_at_once(rig):
    rig.ex.fault[ALGO].append(("answer", bad(-2021)))
    got = rig.keeper.open(rig.plan())
    assert got.reason == Why.STOP_PASSED and rig.ex.flat and rig.last.reason == Why.STOP_PASSED
    assert rig.stopped is None  # giá chạy nhanh là chuyện thường, không phải lỗi


@pytest.mark.parametrize("fault", [("answer", bad(-4120)), ("drop", LOST), ("drop", NO_NET),
                                   ("answer", httpx.Response(503, text="x"))])
def test_no_stop_within_the_limit_closes_and_pauses(rig, fault):
    rig.ex.fault[ALGO] += [fault] * 100
    got = rig.keeper.open(rig.plan())
    assert got.reason == Why.NO_STOP and rig.ex.flat
    assert rig.stopped == (PAUSED, Why.NO_STOP) and rig.last.reason == Why.NO_STOP
    assert rig.ex.worst_naked < 7


@pytest.mark.parametrize("fault", [
    [("lost", LOST)], [("drop", LOST)], [("drop", NO_NET)] * 3, [("answer", bad(-4509))] * 3,
    [("answer", bad(-4116))],
    [("lost", httpx.Response(200, text="{"))], [("answer", httpx.Response(503, text="x"))]])
def test_a_shaky_connection_still_gets_exactly_one_stop(rig, fault):
    rig.ex.fault[ALGO] += fault
    opened(rig)
    rig.run(25)
    assert [a["algoStatus"] for a in rig.ex.algos] == ["NEW"] and rig.ex.worst_naked < 5.5
    assert rig.stopped is None


def test_someone_elses_close_all_stop_is_in_the_way(rig):
    """Sàn chỉ cho một SL đóng-hết: bot đặt SL theo khối lượng, không đụng SL của người khác."""
    ex = rig.ex
    ex.on_call = lambda m, p, q: (m, p) == ORDER and not ex.algos \
        and ex.algos.append(someones_stop())
    opened(rig)
    own = [a for a in ex.algos if a["clientAlgoId"] != "cua-ban"]
    assert [(a["closePosition"], D(a["quantity"])) for a in own] == [(False, D("0.02"))]
    rig.run(25)
    ex.stop_dies_with_position = False
    assert rig.keeper.close("TEST_CLOSE")
    assert [a["algoStatus"] for a in ex.algos] == ["NEW", "CANCELED"]


def test_a_stop_that_was_accepted_but_never_shows_up_does_not_count(rig):
    rig.ex.fault[READ_ALGO] += [("answer", bad(-2013))] * 500
    got = rig.keeper.open(rig.plan())
    assert got.reason == Why.NO_STOP and rig.held == 0


@pytest.mark.parametrize("status", ["CANCELED", "EXPIRED", "REJECTED"])
def test_lost_stop_is_put_back_and_reported(rig, status):
    ex = opened(rig).ex
    rig.run(20)
    ex.algos[0]["algoStatus"] = status
    ex.worst_naked = ex.naked_run = 0.0
    rig.run(12)
    assert ex.worst_naked < 11 and ex.covered("ETHUSDT", rig.held)
    assert rig.stopped == (PAUSED, Why.STOP_LOST) and rig.keeper.trade.must_close is None
    assert rig.steps[-4:] == [S.STOP_GONE, S.INCIDENT, S.STOP_SEND, S.STOP_LIVE]
    ex.algos[-1]["algoStatus"] = status  # lần hai: vẫn đặt lại, không dừng bot lần nữa
    rig.run(12)
    assert ex.covered("ETHUSDT", rig.held) and rig.steps.count(S.INCIDENT) == 1


def test_a_stop_at_another_price_or_size_does_not_count(rig):
    ex = opened(rig).ex
    for change in ({"triggerPrice": "1400"}, {"closePosition": False, "quantity": "0.001"},
                   {"side": "BUY"}):
        before = len(ex.algos)
        ex.one_close_all = False
        ex.algos[-1] |= change
        rig.run(12)
        assert len(ex.algos) == before + 1, change
    assert D(ex.algos[-1]["triggerPrice"]) == 1530


def test_stop_fired_but_position_still_there(rig):
    ex = opened(rig).ex
    ex.algos[0]["algoStatus"] = "TRIGGERED"
    rig.run(25)
    assert ex.flat and rig.last.reason == Why.STOP_STUCK and rig.stopped == (PAUSED, Why.STOP_STUCK)


def test_stop_fired_and_the_position_list_is_late(rig):
    ex = opened(rig).ex
    rig.run(12)
    ex.position_lag = ex.fills_lag = 3.0
    ex.go("ETHUSDT", "1529")
    rig.run(25)
    assert rig.last.reason == Why.STOP_HIT and rig.stopped is None
    assert len(ex.sent(*ORDER)) == 1


# --- ai đóng: sàn ghi trễ --------------------------------------------------------------------
# Lệnh tập ngày 25/12 và 28/12: SL chạm mà sổ ghi "bạn đóng trên trang demo".

SHOWN = ["TRIGGERING", "TRIGGERED", "FINISHED", "NEW", "CHỮ_LẠ", None]


@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
@pytest.mark.parametrize("lag", [0.5, 3.0, 25.0])
@pytest.mark.parametrize("shown", SHOWN)
def test_stop_hit_is_not_blamed_on_the_user_when_the_exchange_is_late(rig, side, lag, shown):
    ex = opened(rig, side).ex
    rig.run(12)
    ex.fired_lag, ex.fired_shown = lag, shown
    ex.go("ETHUSDT", "1529" if side is Side.LONG else "1571")
    rig.run(45)
    assert (rig.last.step, rig.last.reason) == (S.CLOSED, Why.STOP_HIT)
    assert rig.stopped is None and len(ex.sent(*ORDER)) == 1 and rig.steps.count(S.CLOSED) == 1


def test_waiting_for_the_exchange_survives_a_restart(rig):
    ex = opened(rig).ex
    ex.fired_lag = 25.0
    ex.go("ETHUSDT", "1529")
    rig.run(12)
    assert rig.keeper.trade.end is None
    assert rig.keeper.open(rig.plan()).reason == "TRADE_OPEN"  # chưa khép sổ thì chưa vào lệnh mới
    rig.boot()
    rig.run(25)
    assert rig.last.reason == Why.STOP_HIT and rig.stopped is None


def test_exchange_never_says_which_order_the_stop_made(rig):
    """Không đoán: SL đã chạm nhưng không biết có phải nó đóng phần cuối không."""
    ex = opened(rig).ex
    ex.fired_lag = 1e9
    ex.go("ETHUSDT", "1529")
    rig.run(WHO_BUDGET - 5)
    assert rig.keeper.trade.end is None
    rig.run(20)
    assert (rig.last.reason, rig.last.realized) == (Why.UNKNOWN, D("-0.424"))
    assert rig.stopped is None and ex.flat


@pytest.mark.parametrize("shown", ["NEW", None])
def test_hand_close_is_still_a_hand_close_when_the_stop_never_settles(rig, shown):
    """SL đặt quá ba ngày thì sàn quên luôn khi nó mất; chưa chạm thì không phải SL đóng."""
    ex = opened(rig).ex
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    ex.algos[0]["fired_at"], ex.fired_lag, ex.fired_shown = ex.t, 1e9, shown
    rig.run(WHO_BUDGET - 5)
    assert rig.keeper.trade.end is None
    rig.run(20)
    assert rig.last.reason == Why.BY_HAND and rig.stopped is None


def test_hand_close_is_written_at_once_when_the_stop_is_known_to_be_gone(rig):
    ex = opened(rig).ex
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    rig.keeper.keep()
    assert rig.last.reason == Why.BY_HAND


@pytest.mark.parametrize(("lag", "why"), [(15.0, Why.BY_HAND), (1e9, Why.UNKNOWN)])
def test_closing_order_is_looked_up_again(rig, lag, why):
    ex = opened(rig).ex
    ex.order_lag = lag
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    rig.run(WHO_BUDGET + 20)
    assert rig.last.reason == why and rig.stopped is None


def test_stop_took_a_part_and_the_user_closed_the_rest(rig):
    """Lý do ghi theo lệnh đóng phần **cuối**, không phải cứ có SL chạm là SL đóng."""
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    rig.keeper.move_stop(D(1560))
    rig.run(12)
    ex.by_hand("ETHUSDT", "BUY", "0.01")
    ex.go("ETHUSDT", "1559")  # SL theo khối lượng: chỉ đóng 0,02
    assert rig.held == D("0.01")
    ex.by_hand("ETHUSDT", "SELL", "0.01")
    rig.keeper.keep()
    assert rig.last.reason == Why.BY_HAND and ex.flat


def test_waiting_leaves_time_to_read_the_funding():
    assert EVERY < WHO_BUDGET <= FUNDING_BUDGET / 2


def test_own_close_does_not_wait_for_the_stop(rig):
    ex = opened(rig).ex
    ex.algos[0]["fired_at"], ex.fired_lag = ex.t, 1e9
    rig.halt = True
    rig.run(3)
    assert rig.last.reason == Why.HALT and ex.flat


def test_liquidation_is_noticed_even_when_the_order_shows_up_late(rig):
    ex = opened(rig).ex
    ex.order_lag = 15.0
    ex.liquidate("ETHUSDT")
    rig.run(30)
    assert rig.stopped == (HALTED, Why.LIQUIDATED) and rig.last.reason == Why.LIQUIDATED


def test_log_says_what_the_exchange_answered(rig, caplog):
    """Ghi nhầm lần nữa thì phải biết sàn đã trả gì."""
    ex = opened(rig).ex
    ex.fired_lag = 5.0
    caplog.set_level("INFO", "crypto_trading.execution")
    ex.go("ETHUSDT", "1529")
    rig.run(20)
    [seen] = [r for r in caplog.records if hasattr(r, "closed_by")]
    assert (seen.stops, seen.closed_by, seen.reason) == (
        ["TRIGGERING", "NOT_FOUND"], f"sl_{ex.algos[0]['algoId']}", None)


def test_liquidation_does_not_wait_for_the_stop(rig):
    ex = opened(rig).ex
    ex.algos[0]["fired_at"], ex.fired_lag = ex.t, 1e9
    ex.liquidate("ETHUSDT")
    rig.keeper.keep()
    assert rig.stopped == (HALTED, Why.LIQUIDATED) and rig.last.reason == Why.LIQUIDATED


# --- đóng, người khác chen vào, thanh lý -----------------------------------------------------

@pytest.mark.parametrize("lag", [0.0, 3.0])
def test_closed_by_hand(rig, lag):
    ex = opened(rig).ex
    rig.run(12)
    ex.position_lag = lag
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    rig.run(25)
    assert (rig.last.step, rig.last.reason) == (S.CLOSED, Why.BY_HAND)
    assert ex.flat and rig.stopped is None and len(ex.sent(*ORDER)) == 1


def test_leftover_stop_is_cancelled_after_a_hand_close(rig):
    """SL sót lại sẽ đóng nhầm lệnh sau."""
    ex = opened(rig).ex
    ex.stop_dies_with_position = False
    ex.algos.append(someones_stop())
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    rig.run(12)
    assert [a["algoStatus"] for a in ex.algos] == ["CANCELED", "NEW"]
    assert rig.last.reason == Why.BY_HAND


@pytest.mark.parametrize("name", [f"{f}1" if f.endswith("-") else f for f in FORCED])
def test_liquidation_halts_the_bot(rig, name):
    ex = opened(rig).ex
    ex.liquidate("ETHUSDT", name)
    rig.run(12)
    assert rig.last.reason == Why.LIQUIDATED and rig.stopped == (HALTED, Why.LIQUIDATED)


@pytest.mark.parametrize(("side", "qty", "left"), [("BUY", "0.03", "0.03"), ("SELL", "0.005", 0)])
def test_someone_adds_or_takes_some(rig, side, qty, left):
    """Báo và dừng, giữ nguyên SL; lúc đóng chỉ đóng phần của bot."""
    ex = opened(rig).ex
    ex.by_hand("ETHUSDT", side, qty)
    rig.run(12)
    assert rig.stopped == (PAUSED, Why.FOREIGN) and rig.steps[-1] is S.INCIDENT
    assert ex.covered("ETHUSDT", rig.held)
    assert rig.keeper.close("TEST_CLOSE") and rig.held == D(left)


def test_position_flipped_by_someone(rig):
    ex = opened(rig).ex
    ex.by_hand("ETHUSDT", "SELL", "0.05")
    rig.run(12)
    assert rig.last.step is S.CLOSED and rig.held == D("-0.03") and len(ex.sent(*ORDER)) == 1


def test_close_refused_as_reduce_only_clears_own_stops_first(rig):
    ex = opened(rig).ex
    ex.stops_block_closing = True
    ex.algos.append(someones_stop(symbol="BTCUSDT"))
    assert rig.keeper.close("TEST_CLOSE") and rig.held == 0
    assert [a["algoStatus"] for a in ex.algos] == ["CANCELED", "NEW"]


def test_one_refusal_does_not_cost_the_stop(rig):
    """-2022 lần đầu có thể chỉ do sàn chậm: chưa được bỏ SL."""
    ex = opened(rig).ex
    ex.fault[ORDER].append(("answer", bad(-2022)))
    assert rig.keeper.close("TEST_CLOSE") and not ex.sent("DELETE", "/fapi/v1/algoOrder")


def test_own_close_is_recognised_after_a_crash(rig):
    """Người khác thêm 0,03; bot vừa gửi lệnh đóng thì sập: mở lại không đóng nhầm phần kia."""
    ex = opened(rig).ex
    ex.by_hand("ETHUSDT", "BUY", "0.03")
    rig.run(12)

    def die(m, p, q):
        if (m, p) != ORDER and rig.held == D("0.03"):
            raise Died
    ex.on_call = die
    with pytest.raises(Died):
        rig.keeper.close("TEST_CLOSE")
    ex.on_call = None
    rig.store.add(TradeEvent(event_id=new_id("tr"), trade_id=rig.keeper.trade.plan.trade_id,
                             step=S.MUST_CLOSE, at=ex.clock(), reason="TEST_CLOSE"))
    rig.store.add(TradeEvent(event_id=new_id("tr"), trade_id=rig.keeper.trade.plan.trade_id,
                             step=S.CLOSE_SEND, at=ex.clock(), n=1, qty=D("0.02")))
    rig.boot()
    rig.run(12)
    assert rig.held == D("0.03") and rig.last.step is S.CLOSED


def test_close_asked_while_the_entry_is_still_unknown(rig):
    ex, out = rig.ex, [True]
    ex.fault[ORDER].append(("lost", LOST))

    def net(m, p, q):
        if out[0] and rig.entries and (m, p) != ORDER:
            raise NO_NET
    ex.on_call = net
    assert rig.keeper.open(rig.plan()).reason == "PENDING"
    assert not rig.keeper.close("TEST_CLOSE") and not rig.keeper.close("TEST_AGAIN")
    assert rig.steps == [S.SEND, S.MUST_CLOSE]
    out[0] = False
    rig.run(12)
    assert ex.flat and rig.last.reason == "TEST_CLOSE" and not ex.sent(*ALGO)


def test_close_goes_on_through_a_bad_connection(rig):
    ex = opened(rig).ex
    ex.fault[ORDER] += [("lost", LOST), ("drop", LOST), ("drop", NO_NET)]
    ex.fills_lag = 2.0
    rig.keeper.close("TEST_CLOSE")
    rig.run(30)
    assert ex.flat and rig.last.reason == "TEST_CLOSE" and rig.stopped is None


def test_close_refused_for_an_hour_does_not_flood_the_exchange(rig):
    ex = opened(rig).ex
    ex.fault[ORDER] += [("answer", bad(-4131))] * 100_000
    rig.keeper.close("TEST_CLOSE")
    rig.run(3600)
    assert rig.held and ex.covered("ETHUSDT", rig.held) and rig.keeper.problem
    calls, minutes = len(ex.calls), ex.t / 60
    assert calls / minutes < 80 and len(rig.steps) < 1500
    ex.fault[ORDER].clear()
    rig.boot()
    before = len(ex.calls)
    rig.run(12)
    assert ex.flat and len(ex.calls) - before < 150
    rig.run(70)  # vừa qua 10:00: đợi sàn ghi xong funding
    assert rig.last.reason == "TEST_CLOSE"


def test_every_close_order_has_its_own_id(rig):
    ex = opened(rig).ex
    ex.fill_ratio = D("0.5")
    rig.keeper.close("TEST_CLOSE")
    ids = [p["newClientOrderId"] for p in ex.sent(*ORDER)][1:]
    assert len(ids) > 1 and len(set(ids)) == len(ids)
    rig.run(12)
    assert ex.flat and rig.last.qty == D("0.02")


def test_stop_unknown_to_the_record_is_still_recognised(rig):
    """DB hỏng lúc đặt SL, máy sập, SL chạm trước khi mở lại: vẫn biết là SL của mình."""
    rig.ex.on_call = lambda m, p, q: (m, p) == ORDER and setattr(rig, "db_down", True)
    opened(rig)
    rig.ex.on_call, rig.db_down = None, False
    rig.ex.go("ETHUSDT", "1529")
    rig.boot()
    rig.run(12)
    assert rig.steps == [S.SEND, S.FILLED, S.CLOSED] and rig.last.reason == Why.STOP_HIT


def test_close_that_cannot_reach_the_exchange_is_retried_later(rig):
    ex = opened(rig).ex
    ex.on_call = lambda m, p, q: (_ for _ in ()).throw(NO_NET)
    assert not rig.keeper.close("TEST_CLOSE") and rig.held == D("0.02")
    assert rig.keeper.problem == "NETWORK_ERROR" and rig.keeper.keep() == 1
    rig.boot()  # quyết định đóng nằm trong sổ, máy khởi động lại vẫn đóng
    ex.on_call = None
    rig.run(12)
    assert ex.flat and rig.last.reason == "TEST_CLOSE"


def test_exchange_wiped_the_account(rig):
    ex = opened(rig).ex
    ex.wipe()
    rig.run(UNEXPLAINED - 20)
    assert rig.keeper.trade.end is None  # chưa đủ lâu để kết luận
    rig.run(40)
    assert (rig.last.step, rig.last.reason, rig.last.realized) == (S.CLOSED, Why.UNEXPLAINED, None)
    assert rig.stopped == (PAUSED, Why.UNEXPLAINED)


def test_wiped_account_with_a_leftover_stop(rig):
    ex = opened(rig).ex
    ex.wipe()
    ex.algos[0]["algoStatus"] = "NEW"
    rig.run(UNEXPLAINED + 20)
    assert rig.last.reason == Why.UNEXPLAINED and ex.algos[0]["algoStatus"] == "CANCELED"


def test_stop_missing_from_the_list_but_known_by_name(rig):
    ex = opened(rig).ex
    ex.fault[OPEN_ALGO] += [("answer", httpx.Response(200, json=[]))] * 3
    rig.run(40)
    assert len(ex.sent(*ALGO)) == 1 and rig.stopped is None


def test_one_odd_reading_is_not_a_stranger(rig):
    ex = opened(rig).ex
    ex.fault[HELD].append(("answer", httpx.Response(200, json=[
        {"symbol": "ETHUSDT", "positionAmt": "0.01"}])))
    rig.run(40)
    assert rig.stopped is None and rig.steps[-1] is S.STOP_LIVE


def test_position_list_that_never_catches_up_is_reported(rig):
    """Lịch sử nói đã đóng, danh sách vị thế mãi nói còn, SL thì mất: không im lặng đợi mãi."""
    ex = opened(rig).ex
    rig.run(12)
    ex.position_lag = 10**6
    ex.moves.insert(0, (-(10**7), "ETHUSDT", D("0.02")))
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    rig.run(30)
    assert rig.stopped == (PAUSED, Why.STOP_LOST) and ex.amt["ETHUSDT"] == 0


def test_clock_corrected_right_after_the_fill(rig):
    ex, real, jump = rig.ex, rig.ex.ms, [0]
    ex.ms = lambda: real() + jump[0]
    ex.on_call = lambda m, p, q: (m, p) == ALGO and not jump[0] and jump.insert(0, 5000)
    opened(rig)
    assert ex.worst_naked < 1.5


def test_clock_corrected_under_our_feet(rig):
    """Windows vừa chỉnh giờ: số đo cũ (chưa tới 1 phút) sai, sàn báo lệch giờ thì đo lại ngay."""
    ex = opened(rig).ex
    ex.fault[HELD].append(("answer", bad(-1021)))
    rig.keeper.keep()
    assert rig.keeper.problem == "TIMESTAMP_OUT_OF_WINDOW"
    asked = len(ex.sent("GET", "/fapi/v1/time"))
    rig.keeper.keep()
    assert len(ex.sent("GET", "/fapi/v1/time")) == asked + 1 and rig.keeper.problem is None


def test_position_list_empty_for_a_moment_changes_nothing(rig):
    ex = opened(rig).ex
    ex.fault[HELD] += [("answer", httpx.Response(200, json=[]))] * 3
    rig.run(40)
    assert rig.steps[-1] is S.STOP_LIVE and len(ex.sent(*ORDER)) == 1 and rig.stopped is None


def test_strangers_position_pauses_once(rig):
    ex = rig.ex
    ex.by_hand("BTCUSDT", "BUY", "0.002")
    rig.keeper.keep()
    assert rig.stopped is None
    rig.run(60)
    assert rig.stopped == (PAUSED, Why.FOREIGN)
    # Người dùng mở lại khi vị thế đó vẫn còn: không dừng lại lần nữa, nhưng cũng không vào lệnh.
    rig.resume()
    rig.run(60)
    assert rig.stopped is None and rig.keeper.open(rig.plan()).reason == "POSITION_EXISTS"
    assert not ex.sent(*ORDER) and ex.amt["BTCUSDT"] == D("0.002")


# --- DB hỏng, 429, 418, máy ngủ ---------------------------------------------------------------

def test_database_down_never_delays_the_stop(rig):
    rig.ex.on_call = lambda m, p, q: (m, p) == ORDER and setattr(rig, "db_down", True)
    opened(rig)
    assert rig.ex.worst_naked < 0.3 and rig.ex.covered("ETHUSDT", rig.held)
    assert rig.keeper.open(rig.plan()).reason == "TRADE_OPEN"
    assert rig.keeper.keep() == 1  # còn việc chưa ghi: thử lại sớm
    rig.db_down = False
    assert rig.steps == [S.SEND]
    rig.run(3)
    assert rig.steps == [S.SEND, S.FILLED, S.STOP_SEND, S.STOP_LIVE]


def test_database_down_does_not_stop_a_close(rig):
    opened(rig)
    rig.db_down = True
    assert rig.keeper.close("TEST_CLOSE") and rig.ex.flat
    calls = len(rig.ex.calls)
    assert rig.keeper.open(rig.plan()).reason == "DB" and len(rig.ex.calls) == calls
    rig.db_down = False
    rig.run(3)
    assert rig.last.reason == "TEST_CLOSE" and opened(rig)


def test_database_dies_and_then_the_machine_too(rig):
    """Sổ chỉ có SEND, sàn đã có vị thế và SL: mở lại phải nhận ra cả hai, không đặt thêm gì."""
    rig.ex.on_call = lambda m, p, q: (m, p) == ORDER and setattr(rig, "db_down", True)
    opened(rig)
    rig.ex.on_call, rig.db_down = None, False
    rig.boot()
    rig.settle()
    assert rig.steps == [S.SEND, S.FILLED, S.STOP_LIVE] and len(rig.ex.algos) == 1
    rig.ex.go("ETHUSDT", "1529")
    rig.run(12)
    assert rig.last.reason == Why.STOP_HIT


def test_ban_halts_and_leaves_the_stop_alone(rig):
    ex = opened(rig).ex
    ex.fault[HELD].append(("answer", httpx.Response(418, headers={"Retry-After": "60"})))
    rig.run(40)
    assert rig.stopped == (HALTED, "IP_BANNED") and ex.covered("ETHUSDT", rig.held)
    calls = len(ex.calls)
    rig.run(60)
    assert len(ex.calls) == calls and rig.keeper.problem == "IP_BANNED"
    rig.boot()
    rig.settle()
    assert rig.keeper.trade.safe


def test_ban_in_the_middle_of_protecting_does_not_crash(rig):
    rig.ex.fault[ALGO].append(("answer", httpx.Response(418)))
    got = rig.keeper.open(rig.plan())
    assert not got.ok and rig.stopped[0] is HALTED
    rig.boot()  # người dùng mở lại sau khi hết cấm: đã quyết đóng thì đóng
    rig.run(12)
    assert rig.ex.flat


def test_rate_limit_slows_down_then_goes_on(rig):
    ex = opened(rig).ex
    ex.fault[HELD].append(("answer", httpx.Response(429, headers={"Retry-After": "25"})))
    start, at = ex.t, []
    ex.on_call = lambda m, p, q: at.append(ex.t - start)
    rig.run(22)
    assert len(at) == 1 and rig.keeper.problem
    ex.go("ETHUSDT", "1529")
    rig.run(40)
    assert rig.last.reason == Why.STOP_HIT and rig.keeper.problem is None


def test_machine_slept_for_hours(rig):
    ex = opened(rig).ex
    ex.slept += 3 * 3600
    ex.go("ETHUSDT", "1529")
    rig.run(75)  # vừa qua giờ tròn: đợi sàn ghi xong funding
    assert rig.last.reason == Why.STOP_HIT


def test_long_trade_reads_every_fill(rig):
    ex = opened(rig).ex
    ex.slept += timedelta(days=30).total_seconds()
    ex.go("ETHUSDT", "1529")
    rig.run(75)  # vừa qua giờ tròn: đợi sàn ghi xong funding
    assert (rig.last.reason, rig.last.realized) == (Why.STOP_HIT, D("-0.424"))


@pytest.mark.parametrize("row", [
    {"symbol": "ETHUSDT", "positionAmt": "0.02", "positionSide": "LONG"},
    {"symbol": "ETHUSDT", "positionAmt": 0.02}, {"positionAmt": "0.02"}])
def test_strange_position_rows_change_nothing(rig, row):
    ex = opened(rig).ex
    ex.fault[HELD].append(("answer", httpx.Response(200, json=[row])))
    rig.keeper.keep()
    assert rig.keeper.problem.startswith("BAD_DATA") and len(ex.sent(*ORDER)) == 1
    rig.keeper.keep()
    assert rig.keeper.problem is None and rig.keeper.trade.safe


def test_reads_do_not_hang_longer_than_orders(rig):
    """Một lần đọc treo 10 giây là ăn hết hạn 5 giây của SL."""
    seen = []

    def call(req):
        seen.append(req.extensions["timeout"]["read"])
        return rig.ex(req)
    desk = DemoDesk(KEYS, guard=rig.guard, clock=rig.ex.clock, transport=httpx.MockTransport(call))
    desk.ready()
    desk.held()
    desk.orders.stop_state("x")
    desk.close()
    assert set(seen) == {3.0}


def test_a_full_page_of_fills_is_not_trusted(rig):
    ex = opened(rig).ex
    ex.trades = [ex.trades[0] | {"id": 10**6 + i} for i in range(999)]
    ex.by_hand("ETHUSDT", "SELL", "0.02")
    rig.run(12)
    assert rig.keeper.problem == "BAD_DATA_userTrades" and rig.keeper.trade.end is None


def test_the_loop_survives_a_bug_and_stops_when_asked(rig, monkeypatch):
    from crypto_trading.execution import keeper as mod
    monkeypatch.setattr(mod, "SOON", 0.001)
    monkeypatch.setattr(mod, "EVERY", 0.001)
    opened(rig)
    real, broken = rig.desk.held, [True]

    def held():
        if broken:
            broken.pop()
            raise RuntimeError("lỗi code")
        return real()
    rig.desk.held = held
    rig.keeper.start()
    thread = rig.keeper._thread
    rig.keeper.start()
    assert rig.keeper._thread is thread
    rig.ex.go("ETHUSDT", "1529")
    end = time.monotonic() + 10
    while rig.keeper.trade.end is None and time.monotonic() < end:
        time.sleep(0.01)
    rig.keeper.stop()
    assert not thread.is_alive() and not broken and rig.keeper.trade.end.reason == Why.STOP_HIT


def test_stopping_the_program_leaves_the_position_protected(rig):
    ex = opened(rig).ex
    sent = [c for c in ex.calls if c[0] != "GET"]
    rig.keeper.start()
    rig.keeper.stop()
    assert [c for c in ex.calls if c[0] != "GET"] == sent and ex.covered("ETHUSDT", rig.held)


# --- giết chương trình ở từng điểm ------------------------------------------------------------

def end_stop(r: Rig) -> None:
    r.ex.go("ETHUSDT", "1529")


def end_close(r: Rig) -> None:
    r.keeper.close("TEST_CLOSE")


def end_hand(r: Rig) -> None:
    if r.held > 0:
        r.ex.by_hand("ETHUSDT", "SELL", str(r.held))


def end_forced(r: Rig) -> None:
    if r.held > 0:
        r.ex.liquidate("ETHUSDT")


FAULTS = {"êm": {}, "mất trả lời lệnh vào": {ORDER: [("lost", LOST)]},
          "mất trả lời SL": {ALGO: [("lost", LOST)]},
          "SL không tới": {ALGO: [("drop", LOST)]},
          "sàn từ chối SL": {ALGO: [("answer", bad(-4120))]},
          "SL bị cản": {ALGO: [("answer", bad(-4130))]}, "sàn báo trễ": {}}


def story(rig: Rig, end) -> None:
    rig.keeper.open(rig.only)
    rig.run(12)
    end(rig)
    rig.run(12)


def recover(rig: Rig, end, down: float) -> None:
    """Mở lại sau ``down`` giây; người dùng làm lại việc đang dở."""
    ex = rig.ex
    ex.pause(down)
    ex.worst_naked = ex.naked_run = 0.0
    rig.boot()
    rig.settle()
    assert ex.worst_naked < 8, "mở lại mà để vị thế không SL quá lâu"
    if rig.held:
        assert rig.keeper.trade.end is None and ex.covered("ETHUSDT", rig.held)
    end(rig)
    rig.run(20)


def check(rig: Rig) -> None:
    ex, written = rig.ex, rig.store.events(rig.only.trade_id)
    assert len(rig.entries) <= 1, "gửi lệnh vào hai lần"
    assert ex.flat, "còn vị thế hoặc SL sót lại"
    if not written:
        assert not rig.entries, "gửi lệnh mà không có trong sổ"
        return
    # Dựng lại từ sổ phải ra đúng thứ đang nhớ, và lãi lỗ đúng bằng số của sàn.
    t, again = rig.keeper.trade, Trade.replay(written)
    assert t == again and t.end is not None
    if t.end.step is S.CLOSED:
        assert t.end.realized == sum(D(x["realizedPnl"]) for x in ex.trades)
    else:
        assert not ex.trades


def fresh(repo, fault: str) -> Rig:
    rig = Rig(repo, DemoExchange())
    rig.only = rig.plan()
    for k, v in FAULTS[fault].items():
        rig.ex.fault[k] += v
    if fault == "sàn báo trễ":
        rig.ex.position_lag, rig.ex.fills_lag = 1.5, 2.5
    return rig


@pytest.mark.parametrize("end", [end_stop, end_close, end_hand, end_forced])
@pytest.mark.parametrize("fault", FAULTS)
def test_killed_at_every_single_point(sqlite_file_repo, fault, end):
    whole = fresh(sqlite_file_repo, fault)
    story(whole, end)
    check(whole)
    total = len(whole.points)
    assert total > 60
    for k in range(1, total + 1):
        rig = fresh(sqlite_file_repo, fault)
        rig.die_at = k
        where = f"giết ở điểm {k}: {whole.points[k - 1]}"
        with pytest.raises(Died, match=whole.points[k - 1]):  # kịch bản chạy y hệt mỗi lần
            story(rig, end)
        try:
            recover(rig, end, down=(0.0, 30.0)[k % 2])
            check(rig)
        except AssertionError as e:
            raise AssertionError(where) from e


@pytest.mark.parametrize("seed", range(6))
def test_killed_again_while_recovering(sqlite_file_repo, seed):
    """Vừa mở lại lại sập tiếp, ở điểm ngẫu nhiên."""
    rnd = random.Random(seed)
    for _ in range(25):
        rig = fresh(sqlite_file_repo, rnd.choice(list(FAULTS)))
        end = rnd.choice([end_stop, end_close, end_hand, end_forced])
        rig.die_at = rnd.randint(8, 70)
        try:
            story(rig, end)
        except Died:
            pass
        for _ in range(rnd.randint(1, 4)):
            rig.die_at = len(rig.points) + rnd.randint(1, 25)
            try:
                recover(rig, end, down=rnd.choice([0.0, 2.0, 30.0]))
            except Died:
                continue
            break
        rig.die_at = None
        recover(rig, end, down=1.0)
        check(rig)


# --- chữ cho người dùng -----------------------------------------------------------------------

def test_every_reason_that_stops_the_bot_has_words():
    stops = {Why.NO_STOP, Why.STOP_LOST, Why.STOP_STUCK, Why.FOREIGN, Why.LATE_ENTRY,
             Why.UNEXPLAINED, Why.LIQUIDATED}
    for why in stops:
        text = texts.reason(why.value)
        assert text != texts.reason("LA_LAM") and "SL" not in text.replace("cắt lỗ (SL)", ""), why
