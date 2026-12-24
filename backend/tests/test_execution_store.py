"""EXE-03: sổ lệnh bot tự đặt (chỉ thêm), hợp đồng dữ liệu, và phép đếm từ lịch sử khớp."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import insert, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.common.ids import new_id
from crypto_trading.contracts.execution import ENDS, OrderPlan, Step, TradeEvent
from crypto_trading.execution.desk import PaidFill
from crypto_trading.execution.keeper import _code
from crypto_trading.execution.trade import StopNote, Trade, count
from crypto_trading.storage.execution import ExecutionStore, TradeOpenError
from crypto_trading.storage.schema import demo_trade_log

D = Decimal
T0 = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
PAUSED, HALTED = SafetyState.PAUSED, SafetyState.HALTED


def plan(n: int = 1, side: Side = Side.LONG, **over) -> OrderPlan:
    long = side is Side.LONG
    return OrderPlan(**({"trade_id": f"{n:040x}", "source": "test-1", "symbol": "ETHUSDT",
                         "side": side, "qty": D("0.02"), "stop": D(1530 if long else 1570),
                         "leverage": 20, "worst_price": D(1553 if long else 1547),
                         "valid_until": T0} | over))


def ev(step: Step, no: int = 1, **fields) -> TradeEvent:
    if step is Step.SEND:
        fields.setdefault("plan", plan(no))
    return TradeEvent(event_id=new_id("tr"), trade_id=f"{no:040x}", step=step, at=T0, **fields)


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def store(request) -> ExecutionStore:
    return ExecutionStore(request.getfixturevalue(request.param))


# --- sổ --------------------------------------------------------------------------------------

def test_events_come_back_as_written(store):
    assert store.latest() == []
    all_ = [ev(Step.SEND), ev(Step.FILLED, order_id=2**40, qty=D("0.020"), at_ms=1798102800275),
            ev(Step.STOP_SEND, n=1, price=D("1530.00")), ev(Step.STOP_LIVE, n=1)]
    store.begin(all_[0])
    for e in all_[1:]:
        store.add(e)
    assert store.latest() == all_ == store.events(f"{1:040x}") and store.events("a" * 40) == []


def test_only_one_open_trade_and_one_send_per_trade(store):
    store.begin(ev(Step.SEND, 1))
    for n in (1, 2):
        with pytest.raises(TradeOpenError):
            store.begin(ev(Step.SEND, n))
    store.add(ev(Step.NOT_FILLED, 1, reason="XX"))
    with pytest.raises(TradeOpenError):
        store.begin(ev(Step.SEND, 1))  # mã đã dùng
    store.begin(ev(Step.SEND, 2))
    assert [e.trade_id for e in store.latest()] == [f"{2:040x}"]
    with pytest.raises(ValueError):
        store.begin(ev(Step.STOP_LIVE, 2, n=1))


def test_counts_only_closed_trades_of_one_source(store):
    for n, (source, step) in enumerate([("drill-1", Step.CLOSED), ("drill-1", Step.NOT_FILLED),
                                        ("other-1", Step.CLOSED), ("drill-1", None)], 1):
        store.begin(ev(Step.SEND, n, plan=plan(n, source=source)))
        if step is not None:
            store.add(ev(step, n, reason="XX"))
    assert (store.closed("drill-1"), store.closed("other-1"), store.closed("x")) == (1, 1, 0)


def test_a_late_fill_reopens_the_trade(store):
    store.begin(ev(Step.SEND))
    store.add(ev(Step.NOT_FILLED, reason="XX"))
    store.add(ev(Step.FILLED, order_id=5, qty=D(1), at_ms=9))
    with pytest.raises(TradeOpenError):
        store.begin(ev(Step.SEND, 2))
    assert Trade.replay(store.latest()).end is None


def test_writing_the_same_event_again_changes_nothing(store):
    store.begin(ev(Step.SEND))
    e = ev(Step.INCIDENT, reason="EXEC_FOREIGN")
    store.add(e, PAUSED)
    store.add(e, HALTED)
    assert len(store.latest()) == 2 and store._repo.last_safety() is None  # vốn đang tạm dừng


def test_incident_and_bot_stop_are_written_together(store):
    store.begin(ev(Step.SEND))
    store.add(ev(Step.INCIDENT, reason="EXEC_LIQUIDATED"), HALTED)
    last = store._repo.last_safety()
    assert (last.to_state, last.reason_code, last.trigger_source) == (
        HALTED, "EXEC_LIQUIDATED", "execution")
    store.add(ev(Step.INCIDENT, reason="EXEC_FOREIGN"), PAUSED)
    store.stop_bot(PAUSED, "EXEC_FOREIGN", T0)
    assert store._repo.last_safety() == last  # đang dừng khẩn thì không hạ xuống tạm dừng


def test_closed_only_once(store):
    store.begin(ev(Step.SEND))
    store.add(ev(Step.CLOSED, reason="XX"))
    with pytest.raises(IntegrityError):
        store.add(ev(Step.CLOSED, reason="XX"))


def test_only_the_demo_exchange_fits_in_the_table(store):
    row = {"event_id": "tr_x", "trade_id": "a", "step": "SEND", "at": T0, "body": {}}
    for bad in ({"env": "MAINNET"}, {"env": "TESTNET", "step": "LA_LAM"}):
        with pytest.raises(IntegrityError), store._repo.engine.begin() as conn:
            conn.execute(insert(demo_trade_log).values(**(row | bad)))


@pytest.mark.parametrize("sql", ["UPDATE demo_trade_log SET step = 'CLOSED'",
                                 "DELETE FROM demo_trade_log", "TRUNCATE demo_trade_log"])
def test_history_cannot_be_changed(pg_repo, sql):
    store = ExecutionStore(pg_repo)
    store.begin(ev(Step.SEND))
    with pytest.raises(DBAPIError, match="demo_trade_log"), pg_repo.engine.begin() as conn:
        conn.execute(text(sql))
    assert len(store.latest()) == 1


def test_two_programs_at_once_only_one_may_send(pg_repo):
    """Mở nhầm hai bản của bot: DB chỉ cho một bản gửi lệnh."""
    for round_ in range(5):
        won, barrier = [], threading.Barrier(6)

        def go(n: int, won=won, barrier=barrier) -> None:
            store = ExecutionStore(pg_repo)
            barrier.wait()
            try:
                store.begin(ev(Step.SEND, n))
                won.append(n)
            except TradeOpenError:
                pass
        threads = [threading.Thread(target=go, args=(round_ * 10 + i // 2 + 1,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert len(won) == 1
        ExecutionStore(pg_repo).add(ev(Step.NOT_FILLED, won[0], reason="XX"))


# --- hợp đồng dữ liệu ------------------------------------------------------------------------

@pytest.mark.parametrize("over", [
    {"stop": D(1553)}, {"stop": D(1560)}, {"qty": D(0)}, {"qty": D(-1)}, {"leverage": 0},
    {"leverage": 126}, {"trade_id": "x"}, {"source": "Có dấu"},
    {"valid_until": T0.replace(tzinfo=None)}])
def test_bad_plan_is_refused(over):
    with pytest.raises(ValidationError):
        plan(**over)
    with pytest.raises(ValidationError):
        plan(side=Side.SHORT, stop=D(1540))


@pytest.mark.parametrize(("step", "fields"), [
    (Step.FILLED, {"order_id": 1, "qty": D(1)}), (Step.FILLED, {}), (Step.NOT_FILLED, {}),
    (Step.STOP_LIVE, {}), (Step.STOP_LIVE, {"n": 1, "reason": "XX"}), (Step.STOP_LIVE, {"n": 0}),
    (Step.STOP_SEND, {"n": 1}), (Step.CLOSE_SEND, {"n": 1}), (Step.MUST_CLOSE, {}),
    (Step.CLOSED, {}), (Step.CLOSED, {"reason": "XX", "n": 1}), (Step.INCIDENT, {}),
    (Step.SEND, {"plan": plan(2)}), (Step.SEND, {"plan": None})])
def test_event_with_missing_or_extra_fields_is_refused(step, fields):
    with pytest.raises(ValidationError):
        ev(step, **fields)


def test_stop_ids_fit_and_are_recognised():
    t = Trade(plan(0xABC))
    for name in (t.entry_id, t.stop_id(999999), t.close_id(999999)):
        assert len(name) <= 36
    assert t.own_stop(t.stop_id(12)) == 12
    for other in (t.close_id(1), t.entry_id, Trade(plan(1 << 100)).stop_id(1), "", "web_1",
                  f"{t.tag}-s", f"{t.tag}-s1x", f"{t.tag}-s²"):
        assert t.own_stop(other) is None


def test_any_exchange_text_becomes_a_valid_reason():
    for raw in ("", "-", "_", "9", "a", "BINANCE_-4120", "không rõ", "x" * 200, "²"):
        assert ev(Step.NOT_FILLED, reason=_code(raw)).reason
    assert _code("BINANCE_-4120") == "BINANCE__4120"


def test_replay_needs_send_first_and_keeps_the_first_reason():
    with pytest.raises(ValueError):
        Trade.replay([ev(Step.STOP_LIVE, n=1)])
    t = Trade.replay([ev(Step.SEND), ev(Step.MUST_CLOSE, reason="AA"),
                      ev(Step.MUST_CLOSE, reason="BB"), ev(Step.STOP_SEND, n=1, price=D(1)),
                      ev(Step.STOP_GONE, n=1, reason="XX"), ev(Step.CLOSE_SEND, n=2, qty=D(1))])
    assert (t.must_close, t.closes, t.stops, t.next_stop) == ("AA", 2, {1: StopNote.GONE}, 2)
    assert ENDS == {Step.NOT_FILLED, Step.CLOSED}


# --- đếm từ lịch sử khớp ---------------------------------------------------------------------

def f(i: int, order: int, buy: bool, qty: str, price: str = "100", pnl: str = "0") -> PaidFill:
    return PaidFill("ETHUSDT", i, order, buy, "BOTH", D(price), D(qty), D(pnl),
                    T0 + timedelta(seconds=i), D("0.01"))


def test_counting_matches_hand_math():
    # Lệnh vào 7 khớp hai lần: 1 giá 100, 3 giá 104 → giá vào 103.
    entry = [f(10, 7, True, "1", "100"), f(11, 7, True, "3", "104")]
    c = count(plan(), 7, D(4), set(), [f(9, 6, False, "5"), *entry])  # lần khớp cũ không tính
    assert (c.entry, c.net, c.own, c.mine, c.entry_price) == (4, 4, 0, 4, 103)
    assert (c.exit_price, c.last_order) == (None, None) and not c.done(D(4)) and not c.done(D(0))
    out = [f(12, 8, False, "1", "110", "7"), f(13, 9, False, "3", "102", "-3")]
    c = count(plan(), 7, D(4), {9}, [*entry, *out])
    assert (c.net, c.own, c.mine, c.exit_price, c.realized, c.last_order) == (0, 3, 0, 104, 4, 9)
    assert c.done(D(0)) and not c.done(D(4))  # danh sách vị thế còn trễ thì đợi


def test_counting_a_short():
    c = count(plan(side=Side.SHORT), 7, D(2), {8}, [f(1, 7, False, "2"), f(2, 8, True, "2")])
    assert c.mine == 0 and c.done(D(0)) and c.done(D(1))  # bot đóng đủ, phần dư là của người khác


@pytest.mark.parametrize("fills", [[], [f(1, 7, True, "1")], [f(1, 6, True, "4")]])
def test_missing_fills_are_never_guessed(fills):
    assert count(plan(), 7, D(4), set(), fills) is None


def test_someone_elses_part_is_not_the_bots():
    entry = f(1, 7, True, "4")
    more = count(plan(), 7, D(4), set(), [entry, f(2, 50, True, "6")])
    assert (more.net, more.mine) == (10, 4)
    closed = count(plan(), 7, D(4), {8}, [entry, f(2, 50, True, "6"), f(3, 8, False, "4")])
    assert closed.mine == 0 and closed.done(D(6))
    less = count(plan(), 7, D(4), set(), [entry, f(2, 50, False, "1")])
    assert less.mine == 3
    flipped = count(plan(), 7, D(4), set(), [entry, f(2, 50, False, "9")])
    assert flipped.mine == 0 and flipped.done(D(-5))
