"""EXE-05: dời SL, thoát theo giờ, dừng khẩn, lãi lỗ sau phí và funding."""

from __future__ import annotations

import time
from datetime import timedelta
from decimal import Decimal

import pytest

from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.contracts.execution import Step
from crypto_trading.execution.keeper import FUNDING_BUDGET, Why
from tests.demo_exchange import DemoExchange, bad
from tests.keeper_rig import ALGO, LOST, ORDER, Died, Rig
from tests.test_keeper import check, opened, recover

D = Decimal
S = Step
CANCEL, INCOME = ("DELETE", "/fapi/v1/algoOrder"), ("GET", "/fapi/v1/income")


@pytest.fixture
def rig(sqlite_file_repo) -> Rig:
    return Rig(sqlite_file_repo)


def live(ex) -> list[tuple[Decimal, bool]]:
    return sorted((D(a["triggerPrice"]), a["closePosition"]) for a in ex.algos
                  if a["algoStatus"] == "NEW")


def net(e) -> Decimal:
    return e.realized - e.fee + e.funding


# --- dời SL -----------------------------------------------------------------------------------

@pytest.mark.parametrize(("side", "levels", "hit", "won"), [
    (Side.LONG, ("1540", "1545", "1560"), "1559", True),
    (Side.SHORT, ("1565", "1555", "1540"), "1541", True)])
def test_stop_moves_and_is_never_missing(rig, side, levels, hit, won):
    ex, start = rig.ex, rig.ex.wallet
    opened(rig, side)
    ex.price["ETHUSDT"] = D("1580") if side is Side.LONG else D("1520")
    ex.worst_naked = ex.naked_run = 0.0
    for i, level in enumerate(levels):
        assert rig.keeper.move_stop(D(level))
        rig.run(12)
        # Sàn chỉ nhận một SL đóng-hết mỗi chiều nên hai loại thay phiên nhau.
        assert live(ex) == [(D(level), bool(i % 2))]
        assert rig.keeper.trade.stop == D(level) and rig.keeper.trade.safe
    assert ex.worst_naked == 0
    ex.go("ETHUSDT", hit)
    rig.run(12)
    end = rig.last
    assert (end.step, end.reason) == (S.CLOSED, Why.STOP_HIT) and ex.flat
    assert (end.realized > 0) is won and net(end) == ex.wallet - start
    assert rig.stopped is None  # dời SL không phải chuyện lạ
    assert rig.steps.count(S.INCIDENT) == 0


def test_new_stop_is_seen_before_the_old_one_goes(rig):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    seen = len(ex.calls)
    rig.keeper.move_stop(D(1560))
    rig.run(12)
    done = [(m, p) for m, p, _ in ex.calls[seen:]]
    asked = ("GET", "/fapi/v1/algoOrder")
    assert done.index(ALGO) < done.index(asked) < done.index(CANCEL)
    assert rig.steps[-4:] == [S.STOP_MOVE, S.STOP_SEND, S.STOP_LIVE, S.STOP_GONE]


def test_old_stop_stays_until_the_new_one_is_seen(rig):
    """Sàn nhận SL mới nhưng hỏi lại thì bảo chưa thấy: SL cũ phải còn nguyên."""
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    ex.fault["GET", "/fapi/v1/algoOrder"] += [("answer", bad(-2013))] * 26
    rig.keeper.move_stop(D(1560))
    rig.keeper.keep()
    assert [price for price, _ in live(ex)] == [D(1530), D(1560)]
    rig.run(30)
    assert [price for price, _ in live(ex)] == [D(1560)] and not ex.flat


@pytest.mark.parametrize(("side", "worse"), [(Side.LONG, ("1530", "1529.99", "1000")),
                                             (Side.SHORT, ("1570", "1571"))])
def test_stop_is_never_loosened(rig, side, worse):
    opened(rig, side)
    for p in worse:
        assert not rig.keeper.move_stop(D(p))
    rig.run(12)
    assert rig.steps[-1] is S.STOP_LIVE and len(rig.ex.sent(*ALGO)) == 1


def test_nothing_to_move_without_a_trade(rig):
    assert not rig.keeper.move_stop(D(1540))
    opened(rig)
    rig.ex.fault[ORDER] += [("answer", bad(-4131))] * 50
    rig.keeper.close("TEST_CLOSE")
    assert not rig.keeper.move_stop(D(1540))  # đang đóng
    rig.ex.fault[ORDER].clear()
    rig.run(12)
    assert rig.ex.flat and not rig.keeper.move_stop(D(1540))


def test_price_already_past_the_new_level_closes_at_once(rig):
    ex = opened(rig).ex
    rig.keeper.move_stop(D(1551))  # giá đang 1.550
    rig.run(12)
    assert ex.flat and rig.last.reason == Why.STOP_PASSED and rig.stopped is None


def test_refused_move_keeps_the_old_stop_and_slows_down(rig):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    ex.fault[ALGO] += [("answer", bad(-4120))] * 1000
    rig.keeper.move_stop(D(1560))
    rig.run(3600)
    assert live(ex) == [(D(1530), True)] and ex.worst_naked < 0.3 and rig.stopped is None
    assert len(ex.sent(*ALGO)) < 16
    ex.fault[ALGO].clear()
    assert rig.keeper.move_stop(D(1561))  # mức mới thì thử lại ngay
    rig.run(12)
    assert live(ex) == [(D(1561), False)]


@pytest.mark.parametrize("fault", ["lost", "drop"])
def test_move_with_a_lost_answer(rig, fault):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    ex.fault[ALGO].append((fault, LOST))
    rig.keeper.move_stop(D(1560))
    rig.run(40)
    assert live(ex) == [(D(1560), False)] and ex.worst_naked < 0.3
    assert len(ex.sent(*ALGO)) == (2 if fault == "lost" else 3)


def test_old_stop_that_refuses_to_go_is_dropped_later(rig):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    ex.fault[CANCEL] += [("drop", LOST)] * 3
    rig.keeper.move_stop(D(1560))
    rig.run(1)
    assert live(ex) == [(D(1530), True), (D(1560), False)]
    rig.run(60)
    assert live(ex) == [(D(1560), False)] and rig.steps.count(S.STOP_SEND) == 2


def test_stop_hit_while_it_is_being_moved(rig):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)

    def crash(m, p, q):
        if (m, p) == CANCEL:
            ex.on_call = None
            ex.go("ETHUSDT", "1520")
    ex.on_call = crash
    rig.keeper.move_stop(D(1560))
    rig.run(20)
    assert ex.flat and rig.last.reason == Why.STOP_HIT and rig.held == 0
    assert len(rig.entries) == 1


def test_move_while_the_db_is_down(rig):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    rig.db_down = True
    assert rig.keeper.move_stop(D(1560))
    rig.run(12)
    assert live(ex) == [(D(1560), False)]
    rig.boot()  # sập luôn: sổ không biết gì về lần dời
    rig.db_down = False
    rig.run(30)
    assert live(ex) == [(D(1560), False)] and rig.stopped is None
    ex.go("ETHUSDT", "1559")
    rig.run(12)
    assert rig.last.reason == Why.STOP_HIT


def test_lost_moved_stop_comes_back_at_the_moved_level(rig):
    ex = opened(rig).ex
    ex.price["ETHUSDT"] = D(1580)
    rig.keeper.move_stop(D(1560))
    rig.run(12)
    for a in ex.algos:
        a["algoStatus"] = "CANCELED"
    rig.run(20)
    assert live(ex) == [(D(1560), True)]
    assert rig.stopped == (SafetyState.PAUSED, Why.STOP_LOST.value)


def test_stop_that_is_too_wide_is_not_a_stop(rig):
    """Trên sàn có SL đúng mã nhưng xa hơn mức đã tính: không tính là đang được bảo vệ."""
    ex = opened(rig).ex
    planned = live(ex)[0][0]
    ex.algos[-1]["triggerPrice"] = "1300"
    rig.run(20)
    assert ex.flat or planned in [price for price, _ in live(ex)]


# --- thoát theo giờ, dừng khẩn ----------------------------------------------------------------

def test_leaves_when_the_time_is_up(rig):
    ex = rig.ex
    opened(rig, exit_at=ex.clock() + timedelta(minutes=30))
    rig.run(29 * 60)
    assert rig.held and rig.last.step is S.STOP_LIVE
    rig.run(80)
    assert ex.flat and rig.last.reason == Why.TIME_UP and rig.stopped is None


def test_time_is_up_even_after_a_restart(rig):
    opened(rig, exit_at=rig.ex.clock() + timedelta(minutes=30))
    rig.ex.pause(45 * 60)
    rig.boot()
    rig.run(12)
    assert rig.ex.flat and rig.last.reason == Why.TIME_UP


def test_emergency_stop_closes_the_trade(rig):
    opened(rig)
    rig.halt = True
    rig.run(12)
    assert rig.ex.flat and rig.last.reason == Why.HALT and rig.ex.worst_naked < 0.3


def test_emergency_stop_without_a_network(rig):
    ex = opened(rig).ex

    def net_down(m, p, q):
        raise LOST
    ex.on_call = net_down
    rig.halt = True
    rig.run(300)
    assert rig.held and ex.covered("ETHUSDT", rig.held) and rig.keeper.problem
    ex.on_call = None
    rig.run(12)
    assert ex.flat and rig.last.reason == Why.HALT


def test_emergency_stop_while_the_entry_is_unknown(rig):
    ex, out = rig.ex, [True]
    ex.fault[ORDER].append(("lost", LOST))

    def net_down(m, p, q):
        if out[0] and rig.entries and (m, p) != ORDER:
            raise LOST
    ex.on_call = net_down
    assert rig.keeper.open(rig.plan()).reason == "PENDING"
    rig.halt, out[0] = True, False
    rig.run(15)
    assert ex.flat and rig.last.reason == Why.HALT


def test_no_new_trade_is_closed_twice(rig):
    opened(rig)
    rig.halt = True
    rig.run(60)
    assert rig.steps.count(S.CLOSE_SEND) == 1 and rig.steps.count(S.CLOSED) == 1


# --- phí, funding -----------------------------------------------------------------------------

def test_result_matches_the_wallet_to_the_last_digit(rig):
    ex, start = rig.ex, rig.ex.wallet
    opened(rig)
    ex.pause(7 * 3600 - 30)  # 16:00: sàn thu funding
    ex.pause(35)
    ex.fund("ETHUSDT", "-0.0031")
    ex.fund("BTCUSDT", "-9")  # của cặp khác
    ex.wallet += 9
    rig.run(600)
    ex.go("ETHUSDT", "1529")
    rig.run(12)
    e = rig.last
    assert (e.reason, e.funding, e.realized) == (Why.STOP_HIT, D("-0.0031"), D("-0.424"))
    # Phí 0,04 % của 0,02 × 1.550,10 và 0,02 × 1.528,90.
    assert e.fee == D("0.02463200") and net(e) == ex.wallet - start


def test_waits_for_funding_when_closed_right_on_the_hour(rig):
    ex = opened(rig).ex
    ex.pause(7 * 3600 - 5)
    ex.go("ETHUSDT", "1529.5")
    ex.pause(3)
    ex.t = 7 * 3600 + 2.0
    ex.go("ETHUSDT", "1529")  # SL khớp ngay trước mốc thì không cần đợi funding của mốc đó
    rig.run(3)
    assert rig.last.step is S.CLOSED


def test_funding_written_late_is_still_counted(rig):
    ex = opened(rig).ex
    ex.t = 7 * 3600 + 2.0
    ex.go("ETHUSDT", "1529")
    rig.run(20)
    assert rig.keeper.trade.end is None and ex.flat
    ex.fund("ETHUSDT", "-0.0031")
    ex.incomes[-1]["time"] = ex.ms() - 21_000 - (ex.ms() - 21_000) % 1000
    ex.incomes[-1]["time"] = int((7 * 3600) * 1000) + ex.ms() - int(ex.t * 1000)
    rig.run(60)
    assert rig.last.funding == D("-0.0031")


def test_short_funding_outage_is_waited_out(rig):
    ex = opened(rig).ex
    ex.pause(60)
    ex.fund("ETHUSDT", "-0.0031")
    ex.pause(60)
    ex.fault[INCOME] += [("answer", bad(-1000, 500))] * 3
    ex.go("ETHUSDT", "1529")
    rig.run(60)
    assert rig.last.step is S.CLOSED and rig.last.funding == D("-0.0031")


def test_side_job_that_crashes_does_not_stop_the_guarding(rig):
    """Phần quyết lệnh hỏng bất ngờ: luồng canh lệnh vẫn chạy tiếp."""
    calls = []

    def crash():
        calls.append(1)
        raise RuntimeError("lỗi code")
    rig.keeper.after = crash
    rig.keeper.start()
    end = time.monotonic() + 10
    while len(calls) < 3 and time.monotonic() < end:
        rig.keeper.kick()
        time.sleep(0.01)
    rig.keeper.stop()
    assert len(calls) >= 3


def test_unreadable_funding_does_not_hold_the_trade_forever(rig):
    ex = opened(rig).ex
    ex.fault[INCOME] += [("answer", bad(-1000, 500))] * 1000
    ex.go("ETHUSDT", "1529")
    rig.run(FUNDING_BUDGET + 30)
    e = rig.last
    assert e.step is S.CLOSED and e.funding is None and e.fee is not None


def test_fee_paid_in_another_coin_is_unknown_not_zero(rig):
    ex = opened(rig).ex
    ex.trades[0]["commissionAsset"] = "BNB"
    ex.go("ETHUSDT", "1529")
    rig.run(12)
    assert rig.last.fee is None and rig.last.realized == D("-0.424")


# --- giết ở từng điểm khi đang dời SL và khi hết giờ ------------------------------------------

def move_then_hit(r: Rig) -> None:
    if r.held > 0 and r.ex.price["ETHUSDT"] < 1580:
        r.ex.price["ETHUSDT"] = D(1580)
    r.keeper.move_stop(D(1560))
    r.run(12)
    r.keeper.move_stop(D(1570))
    r.run(12)
    r.ex.go("ETHUSDT", "1569")


def halt(r: Rig) -> None:
    r.halt = True
    r.keeper.keep()


FAULTS = {"êm": {}, "mất trả lời": {ALGO: [None, ("lost", LOST)], CANCEL: [("lost", LOST)]},
          "không tới sàn": {ALGO: [None, ("drop", LOST)], CANCEL: [("drop", LOST)]}}


def fresh(repo, fault: str) -> Rig:
    rig = Rig(repo, DemoExchange())
    rig.only = rig.plan()
    for k, v in FAULTS[fault].items():
        rig.ex.fault[k] += v
    return rig


def story(rig: Rig, end) -> None:
    rig.keeper.open(rig.only)
    rig.run(12)
    end(rig)
    rig.run(12)


@pytest.mark.parametrize("end", [move_then_hit, halt])
@pytest.mark.parametrize("fault", FAULTS)
def test_killed_at_every_point_while_moving_or_stopping(sqlite_file_repo, fault, end):
    whole = fresh(sqlite_file_repo, fault)
    story(whole, end)
    check(whole)
    for k in range(1, len(whole.points) + 1):
        rig = fresh(sqlite_file_repo, fault)
        rig.die_at = k
        with pytest.raises(Died, match=whole.points[k - 1]):
            story(rig, end)
        try:
            recover(rig, end, down=(0.0, 30.0)[k % 2])
            check(rig)
        except AssertionError as e:
            raise AssertionError(f"giết ở điểm {k}: {whole.points[k - 1]}") from e
