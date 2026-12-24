"""EXE-04, EXE-05: bot tự quyết vào lệnh bằng tiền giả."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from crypto_trading.common.enums import BinanceEnv, SafetyState, Side
from crypto_trading.config.demo_trade import DemoTradeSetup
from crypto_trading.contracts.decision import Outcome
from crypto_trading.contracts.demo_bot import BotSetup
from crypto_trading.contracts.demo_profile import DemoSettings
from crypto_trading.contracts.execution import Step, TradeEvent
from crypto_trading.contracts.risk_ledger import LedgerKind
from crypto_trading.contracts.symbol_rules import RulesError
from crypto_trading.execution.auto import APPROVED_FOR, Wait, booked, net, order_plan
from crypto_trading.execution.bot import setup_of
from crypto_trading.execution.keeper import Why
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.strategy import breakout, day_range, drill, registry, reversal, rotation
from tests.bot_rig import BAR, BTC, ETH, H4, BotRig
from tests.demo_exchange import DemoExchange, bad
from tests.keeper_rig import KEYS, LOST, ORDER
from tests.test_market_facts import TEST, rules

D = Decimal
S = Step
HOUR = 3600


def down(method: str, path: str, params: object) -> None:
    raise LOST



@pytest.fixture
def rig(sqlite_file_repo) -> BotRig:
    return BotRig(sqlite_file_repo)


@pytest.fixture
def ready(rig, monkeypatch) -> BotRig:
    """Đã chạy đủ lệnh tập."""
    monkeypatch.setattr(drill, "NEEDED", 0)
    return rig


# --- lệnh tập ----------------------------------------------------------------------------------

def test_a_day_of_drills(rig):
    ex, start = rig.ex, rig.ex.wallet
    rig.run(24 * HOUR)
    done = rig.bot.view()
    assert (done.drills, len(rig.entries)) == (24, 24) and ex.worst_naked < 0.3
    assert [e["side"] for e in rig.entries] == ["SELL", "BUY"] * 12
    assert [e["symbol"] for e in rig.entries[:5]] in (
        [ETH, ETH, BTC, BTC, ETH], [ETH, BTC, BTC, ETH, ETH], [BTC, ETH, ETH, BTC, BTC],
        [BTC, BTC, ETH, ETH, BTC])
    assert ex.margin == {"marginType": "ISOLATED", "leverage": 10}
    assert {t.reason for t in done.history} == {Why.TIME_UP}
    assert sum(t.result for t in done.history) == ex.wallet - start == sum(
        d.result for d in done.days)
    assert [d.closed for d in done.days] == [15, 9]
    for t in done.history:
        assert timedelta(minutes=30) <= t.closed_at - t.sent_at < timedelta(minutes=31, seconds=30)
        assert abs(t.stop / t.entry - 1) < D("0.0051") and t.qty * t.entry < 200
    assert rig.book == []  # lệnh tập không tính vào mức lỗ


def test_starts_at_once_and_only_once_an_hour(rig):
    rig.run(5)
    assert len(rig.entries) == 1 and rig.bot.auto.waiting == Wait.HOLDING
    rig.run(40 * 60)
    assert rig.ex.flat and rig.bot.auto.waiting == Wait.NEXT_HOUR
    for _ in range(3):
        rig.boot()
        rig.run(60)
    assert len(rig.entries) == 1
    rig.run(18 * 60)
    assert len(rig.entries) == 2


def test_crash_right_after_sending_does_not_send_again(rig):
    rig.ex.fault[ORDER].append(("lost", LOST))
    rig.bot.keeper.keep()
    rig.bot.auto.step()
    rig.boot()
    rig.run(120)
    assert len(rig.entries) == 1 and len(rig.held) == 1


def test_unanswered_entry_is_followed_up_at_once(rig):
    """Gửi lệnh vào mà mất câu trả lời: hỏi lại ngay, vì lệnh có thể đã khớp mà chưa có SL."""
    rig.ex.fault[ORDER].append(("lost", LOST))
    assert rig.beat() == 0.0


def test_bad_exchange_rules_do_not_kill_the_loop(rig, monkeypatch):
    def bad_rules(symbol):
        raise RulesError("thiếu bộ lọc")
    monkeypatch.setattr(rig.desk, "rules", bad_rules)
    rig.run(120)
    assert not rig.entries and rig.bot.auto.waiting == Wait.NOT_READ


def test_wallet_is_read_once_a_minute(rig):
    rig.allow = lambda s: False
    rig.run(300)
    assert 4 <= len(rig.ex.sent("GET", "/fapi/v3/account")) <= 6
    assert rig.bot.view().balance == rig.ex.wallet


def test_drill_follows_every_gate(rig):
    rig.allow = lambda s: False
    rig.run(300)
    assert not rig.entries and rig.bot.auto.waiting == Wait.BLOCKED
    assert not rig.ex.sent("POST", "/fapi/v1/leverage")  # đang chặn thì không đụng gì trên sàn
    rig.allow = lambda s: True
    rig.safety.pause("USER_PAUSE", trigger_source="dashboard", actor="user")
    rig.run(300)
    assert not rig.entries and rig.bot.auto.waiting == Wait.NOT_ACTIVE
    rig.resume()
    rig.run(30)
    assert len(rig.entries) == 1


def test_refused_before_sending_is_tried_again_slowly(rig):
    rig.ex.config["dualSidePosition"] = True
    rig.run(600)
    assert not rig.entries and rig.bot.auto.waiting == "ACCOUNT_MODE"
    assert len(rig.ex.sent("GET", "/fapi/v1/accountConfig")) <= 11
    rig.ex.config["dualSidePosition"] = False
    rig.run(90)
    assert len(rig.entries) == 1


def test_refused_by_the_exchange_waits_for_the_next_hour(rig):
    rig.ex.fault[ORDER].append(("answer", bad(-2019)))
    rig.run(50 * 60)
    assert len(rig.entries) == 1 and rig.ex.flat and rig.bot.auto.waiting == Wait.NEXT_HOUR
    rig.run(15 * 60)
    assert len(rig.entries) == 2


def test_somebody_elses_position_stops_the_bot(rig):
    rig.ex.by_hand(BTC, "BUY", "0.01")
    rig.run(120)
    assert not rig.entries and rig.safety.state is SafetyState.PAUSED
    assert rig.held == {BTC: D("0.01")}


def test_no_entry_right_after_a_failed_read(rig):
    """Phần giữ lệnh vừa không đọc được sàn thì nhịp đó không vào lệnh, dù mạng đã có lại."""
    rig.ex.on_call = down
    rig.bot.keeper.keep()
    rig.ex.on_call = None
    rig.bot.auto.step()
    assert not rig.entries and rig.bot.auto.waiting == Wait.NOT_READ
    rig.run(90)
    assert len(rig.entries) == 1


def test_no_network(rig):
    rig.ex.on_call = down
    rig.run(120)
    assert rig.bot.auto.waiting == Wait.NOT_READ and rig.bot.view().problem
    rig.ex.on_call = None
    rig.run(90)
    assert len(rig.entries) == 1 and rig.bot.view().problem is None


def test_emergency_stop_closes_the_drill_and_nothing_new_opens(rig):
    rig.run(60)
    rig.safety.halt("KILL_SWITCH", trigger_source="dashboard", actor="user")
    rig.run(12)
    assert rig.ex.flat
    rig.run(3 * HOUR)
    assert len(rig.entries) == 1 and rig.bot.view().history[0].reason == Why.HALT


def test_pause_keeps_the_trade_and_its_timed_exit(rig):
    rig.run(60)
    rig.safety.pause("USER_PAUSE", trigger_source="dashboard", actor="user")
    rig.run(10 * 60)
    assert rig.held and rig.ex.worst_naked < 0.3
    rig.run(3 * HOUR)
    assert rig.ex.flat and len(rig.entries) == 1


def test_db_down_does_not_stop_the_guarding(rig, monkeypatch):
    """Không đọc được Safety: SL mất vẫn phải được đặt lại."""
    rig.run(60)

    def broken():
        raise OperationalError("x", {}, Exception("mất DB"))
    monkeypatch.setattr(rig.bot, "_safety", broken)
    for a in rig.ex.algos:
        a["algoStatus"] = "CANCELED"
    for _ in range(6):
        rig.ex.pause(rig.bot.keeper.keep())
    [(symbol, qty)] = rig.held.items()
    assert rig.ex.covered(symbol, qty)


# --- theo cổng duyệt ----------------------------------------------------------------------------

def test_no_breakout_before_enough_drills(rig):
    rig.save()
    rig.signal()
    rig.allow = lambda s: False
    [d] = rig.approver.run_once()
    assert d.reasons == ("DRILLING",)


def test_breakout_is_never_allowed_outside_the_demo_list():
    assert registry.enabled() == frozenset() and registry.PASSED == frozenset()
    assert "breakout-1" in registry.FAILED
    assert registry.enabled(frozenset({"breakout-1"})) == frozenset()


@pytest.mark.parametrize(("env", "keys", "want"), [
    (BinanceEnv.TESTNET, KEYS, BotSetup.READY), (BinanceEnv.MAINNET, KEYS, BotSetup.NOT_TESTNET),
    (BinanceEnv.TESTNET, DemoTradeSetup.NO_KEY, BotSetup.NO_KEY),
    (BinanceEnv.TESTNET, DemoTradeSetup.REAL_KEY, BotSetup.REAL_KEY),
    (BinanceEnv.TESTNET, DemoTradeSetup.NO_SECRET, BotSetup.BAD_KEY),
    (BinanceEnv.TESTNET, DemoTradeSetup.SAME_VALUES, BotSetup.BAD_KEY)])
def test_when_the_bot_may_exist(env, keys, want):
    assert setup_of(env, keys) is want


def test_from_signal_to_a_loss_that_locks_the_week(ready):
    rig, ex = ready, ready.ex
    rig.save(capital=100, risk=15, leverage=50, day=15, week=15)
    trade_id = rig.signal()
    start = ex.wallet
    [d] = rig.approver.run_once()
    assert d.outcome is Outcome.APPROVED and d.budget.allowed == 15
    o = d.order
    assert o.loss_at_stop <= 15 and o.loss_at_stop > D("14.7") and o.leverage < 50
    # Giá thanh lý xa hơn SL ít nhất 1,5 lần (DEC-35).
    assert (o.entry - o.liquidation) >= D("1.5") * (o.entry - o.stop) * D("0.999")
    rig.run(12)
    [sent] = rig.entries
    assert (D(sent["quantity"]), sent["side"]) == (o.qty, "BUY")
    assert ex.margin == {"marginType": "ISOLATED", "leverage": o.leverage}
    [sl] = [a for a in ex.algos if a["algoStatus"] == "NEW"]
    assert D(sl["triggerPrice"]) == o.stop == D("1463.16")
    view = rig.bot.view()
    assert view.trade.protected and view.trade.trade_id == trade_id
    assert view.budget.held == rig.book[0].risk

    ex.go(ETH, "1463")
    rig.run(30)
    lost = ex.wallet - start
    assert -15 < lost < -14
    reserve, close = rig.book
    assert (close.kind, close.pnl) == (LedgerKind.CLOSE, lost) and close.week_stop is False
    assert rig.bot.view().history[0].result == lost
    assert rig.bot.view().drills == 0  # lệnh phá vỡ giá không tính là lệnh tập
    # Còn chưa tới 1 USDT của ngày: lệnh nhỏ nhất cũng không vừa, bot dừng tới tuần sau (DEC-63).
    rig.signal(BAR + H4)
    rig.approver.run_once()
    rig.run(12)
    assert rig.safety.state is SafetyState.PAUSED and len(rig.entries) == 1
    lock = rig.bot.ledger.loss_lock()
    assert lock.until.weekday() == 0 and lock.no_room


def test_real_profile_and_demo_profile_do_not_mix(ready):
    rig = ready
    rig.save(capital=100, risk=15)
    assert RiskLedger(rig.repo, clock=rig.ex.clock).budget() is None
    rig.signal()
    rig.run(12, approve=True)
    assert len(rig.entries) == 1 and RiskLedger(rig.repo, clock=rig.ex.clock).events() == []


def test_day_smaller_than_the_trade_shrinks_the_order(ready):
    ready.save(risk=15, day=5, week=10)
    ready.signal()
    [d] = ready.approver.run_once()
    assert d.budget.allowed == 5 and d.budget.limited_by == "DAY" and d.order.loss_at_stop <= 5


def test_no_profile_no_order(ready):
    ready.signal()
    [d] = ready.approver.run_once()
    assert "NO_PROFILE" in d.reasons
    ready.run(60)
    assert not ready.entries and ready.bot.auto.waiting == Wait.NO_SIGNAL


def test_wallet_smaller_than_the_capital_typed_in(ready):
    ready.save(capital=1_000_000)
    ready.signal()
    ready.ex.fault[ORDER].append(("answer", bad(-2019)))
    ready.run(30, approve=True)
    assert ready.ex.flat and [e.kind for e in ready.book] == [
        LedgerKind.RESERVE, LedgerKind.RELEASE]
    assert ready.bot.ledger.budget().held == 0


def test_crash_between_approval_and_sending(ready):
    ready.save()
    ready.signal()
    ready.approver.run_once()
    ready.ex.pause(5)
    ready.boot()
    ready.run(60, approve=True)
    assert not ready.entries
    assert [(e.kind, e.reason) for e in ready.book][1:] == [(LedgerKind.RELEASE, "RESTARTED")]


def test_crash_after_sending_books_the_result_once(ready):
    ready.save()
    ready.signal()
    ready.run(12, approve=True)
    ready.boot()
    ready.ex.go(ETH, "1463")
    for _ in range(3):
        ready.run(12)
        ready.boot()
    ready.run(12)
    assert [e.kind for e in ready.book] == [LedgerKind.RESERVE, LedgerKind.CLOSE]


def test_trade_already_sent_is_never_offered_again(ready):
    """Lệnh đã đóng mà sổ rủi ro chưa kịp khép: chỗ còn giữ không được hiểu là "chưa gửi"."""
    ready.save()
    ready.signal()
    ready.run(12, approve=True)
    ready.ex.go(ETH, "1463")
    while ready.bot.keeper.trade.end is None:
        ready.ex.pause(ready.bot.keeper.keep() or 0.1)
    assert ready.bot.auto._approved() == Wait.NO_SIGNAL and len(ready.entries) == 1


def test_approved_but_blocked_gives_the_room_back(ready):
    ready.save()
    ready.signal()
    ready.approver.run_once()
    ready.allow = lambda s: False
    ready.run(APPROVED_FOR.total_seconds() + 20, approve=True)
    assert not ready.entries
    assert [(e.kind, e.reason) for e in ready.book][1:] == [(LedgerKind.RELEASE, "BLOCKED")]


def test_demo_price_ran_away_after_approval(ready):
    ready.save()
    ready.signal()
    ready.approver.run_once()
    ready.ex.price[ETH] = D("1548")  # hơn 0,1 % so với giá đã tính cỡ lệnh
    ready.run(30)
    assert not ready.entries and ready.bot.auto.waiting == "PRICE"
    ready.ex.price[ETH] = D("1546")
    ready.run(12)
    assert len(ready.entries) == 1


def test_one_trade_at_a_time(ready):
    ready.save(risk=5, day=50, week=50)
    ready.signal()
    ready.run(12, approve=True)
    ready.signal(BAR + H4, symbol=BTC)
    [d] = ready.approver.run_once()
    assert "TRADE_OPEN" in d.reasons
    ready.run(60, approve=True)
    assert len(ready.entries) == 1


def test_new_numbers_only_touch_the_next_trade(ready):
    ready.save(risk=5, day=50, week=50)
    ready.signal()
    ready.run(12, approve=True)
    qty = ready.held[ETH]
    ready.save(risk=10, day=50, week=50, leverage=3)
    ready.run(120, approve=True)
    assert ready.held[ETH] == qty and ready.ex.margin["leverage"] != 3


def test_raising_the_loss_limit_does_not_unlock_the_day(ready):
    ready.save(risk=15, day=15, week=50)
    ready.signal()
    ready.run(12, approve=True)
    ready.ex.go(ETH, "1463")
    ready.run(30)
    before = ready.bot.ledger.budget().day.left
    ready.save(capital=1000, risk=50, day=100, week=100)
    after = ready.bot.ledger.budget()
    assert after.day.left == before < 1 and after.day.limit == 15
    ready.ex.t += 24 * HOUR  # sang ngày mới thì số mới có hiệu lực
    assert ready.bot.ledger.budget().day.limit > 900


def test_wiped_demo_account_is_not_a_loss(ready):
    ready.save()
    ready.signal()
    ready.run(12, approve=True)
    ready.ex.wipe()
    ready.run(300)
    assert [(e.kind, e.reason) for e in ready.book][1:] == [
        (LedgerKind.RELEASE, Why.UNEXPLAINED.value)]
    assert ready.safety.state is SafetyState.PAUSED


@pytest.mark.parametrize("over", [
    {"paper_capital": 0}, {"risk_percent": 0}, {"risk_percent": 100.5}, {"max_leverage": 0},
    {"max_leverage": 126}, {"max_leverage": "50"}, {"daily_loss_percent": 0},
    {"weekly_loss_percent": -1}, {"paper_capital": "NaN"}, {"risk_percent": "1.234"}])
def test_impossible_numbers(over):
    good = dict(paper_capital=100, risk_percent=15, max_leverage=50, daily_loss_percent=15,
                weekly_loss_percent=15)
    DemoSettings(**good)
    with pytest.raises(ValidationError):
        DemoSettings(**good | over)


# --- dời SL theo nến H4 -----------------------------------------------------------------------

@pytest.fixture
def pg(pg_repo, monkeypatch) -> BotRig:
    """Kho nến chỉ chạy trên PostgreSQL."""
    monkeypatch.setattr(drill, "NEEDED", 0)
    return BotRig(pg_repo)


def stop_now(rig) -> Decimal:
    return max(D(a["triggerPrice"]) for a in rig.ex.algos if a["algoStatus"] == "NEW")


def test_trailing_follows_ten_closed_candles(pg):
    rig = pg
    rig.save()
    rig.signal()
    lows = ["1470", "1480", "1490", "1500", "1505", "1510", "1515", "1520", "1525", "1530"]
    rig.candles(*lows)  # nến cuối là nến tín hiệu
    rig.run(12, approve=True)
    rig.run(600)
    assert stop_now(rig) == D("1463.16")  # nến đóng **trước** lúc vào thì chưa dời
    rig.ex.price[ETH] = D(1600)
    rig.ex.t += 4 * HOUR
    rig.candles("1590", first=BAR + H4)
    rig.run(30)
    assert stop_now(rig) == D(1480)  # đáy của 10 nến gần nhất, bỏ nến 1470
    rig.ex.t += 4 * HOUR
    rig.candles("1471", first=BAR + 2 * H4)  # đáy mới thấp hơn: không nới
    rig.run(30)
    assert stop_now(rig) == D(1480) and rig.ex.worst_naked < 0.3
    assert len([a for a in rig.ex.algos if a["algoStatus"] == "NEW"]) == 1
    rig.ex.go(ETH, "1479")
    rig.run(30)
    t = rig.bot.view().history[0]
    assert (t.reason, t.first_stop, t.stop) == (Why.STOP_HIT, D("1463.16"), D(1480))
    assert t.result == rig.book[-1].pnl


def test_trailing_moves_the_stop_at_once(pg):
    """Thấy nến mới là dời ở nhịp kế ngay, không đợi hết 10 giây."""
    rig = pg
    rig.save()
    rig.signal()
    rig.candles(*["1500"] * 10)
    rig.run(12, approve=True)
    rig.ex.price[ETH] = D(1600)
    rig.ex.t += 4 * HOUR
    rig.candles("1590", first=BAR + H4)
    assert rig.beat() == 0.0
    rig.beat()
    assert stop_now(rig) == D(1500)


def test_finer_real_price_does_not_make_the_bot_spin(pg):
    """Sàn thật có bước giá mịn hơn: SL tròn về phía giá vào, và bot không dời đi dời lại."""
    rig = pg
    rig.save()
    rig.signal()
    rig.candles(*["1500.005"] * 10)
    rig.run(12, approve=True)
    rig.ex.price[ETH] = D(1600)
    rig.ex.t += 4 * HOUR
    rig.candles("1590", first=BAR + H4)
    rig.run(30)
    assert stop_now(rig) == D("1500.01") and rig.beat() > 1


def test_new_candle_while_closing_does_not_make_the_bot_spin(pg):
    """Đang đóng mà sàn cho đọc nhưng không nhận lệnh: nến mới không làm bot gọi dồn dập."""
    rig = pg
    rig.save()
    rig.signal()
    rig.candles(*["1500"] * 10)
    rig.run(12, approve=True)
    rig.ex.price[ETH] = D(1600)
    rig.ex.t += 4 * HOUR
    rig.candles("1590", first=BAR + H4)

    def no_orders(method, path, params):
        if method == "POST":
            raise LOST
    rig.ex.on_call = no_orders
    rig.bot.keeper.close(Why.HALT.value)
    assert [rig.beat() > 0 for _ in range(4)] == [True] * 4
    assert stop_now(rig) == D("1463.16") and rig.bot.keeper.trade.must_close == Why.HALT


def test_trailing_with_a_missing_candle_leaves_the_stop(pg):
    rig = pg
    rig.save()
    rig.signal()
    rig.candles(*["1500"] * 9, first=BAR - 9 * H4)  # thiếu nến tín hiệu
    rig.run(12, approve=True)
    rig.ex.price[ETH] = D(1600)
    rig.ex.t += 4 * HOUR
    rig.candles("1590", first=BAR + H4)
    rig.run(30)
    assert stop_now(rig) == D("1463.16")


def test_trailing_level_above_the_demo_price_closes(pg):
    """Râu giá trên demo: giá demo thấp hơn mức SL mới tính từ sàn thật."""
    rig = pg
    rig.save()
    rig.signal()
    rig.candles(*["1550"] * 10)
    rig.run(12, approve=True)
    rig.ex.t += 4 * HOUR
    rig.candles("1551", first=BAR + H4)
    rig.run(30)
    assert rig.ex.flat and rig.bot.view().history[0].reason == Why.STOP_PASSED
    assert rig.safety.state is SafetyState.ACTIVE


# --- số ghi sổ ----------------------------------------------------------------------------------

def closed(**over) -> TradeEvent:
    base = dict(event_id="tr_" + "0" * 32, trade_id="0" * 40, step=S.CLOSED, at=BAR, reason="XX",
                entry=D(100), price=D(90), qty=D(2), realized=D(-20), fee=D("0.2"),
                funding=D("-0.1"))
    return TradeEvent(**{k: v for k, v in (base | over).items() if v is not None})


def test_booked_result():
    assert net(closed()) == booked(closed()) == D("-20.3")
    # Thiếu số thì không bịa cho người xem, còn sổ rủi ro ghi mức dự phòng xấu.
    assert net(closed(fee=None)) is None
    assert booked(closed(fee=None)) == D(-20) - D("0.0005") * 2 * 190 - D("0.1")
    assert booked(closed(funding=None)) == D("-20.2") - D("0.001") * 2 * 100
    assert booked(closed(entry=None, price=None, qty=None, realized=None, fee=None,
                         funding=None)) is None


def test_plan_only_from_an_approved_decision(ready):
    ready.signal()
    [d] = ready.approver.run_once()
    with pytest.raises(ValueError, match="đã duyệt"):
        order_plan(d)


def test_plan_from_a_refusal_that_already_has_a_size(ready):
    """Từ chối vì lý do khác vẫn kèm cỡ lệnh "nếu được vào": không được dựng thành lệnh."""
    ready.save(capital=100, risk=15, leverage=50, day=15, week=15)
    trade_id = ready.signal()
    [d] = ready.approver.run_once()
    assert d.order is not None and order_plan(d).trade_id == trade_id
    refused = d.model_copy(update={"outcome": Outcome.REFUSED, "reasons": ("CLOCK_BAD",)})
    with pytest.raises(ValueError):
        order_plan(refused)


def test_plan_never_outlives_the_signal(ready):
    ready.save(capital=100, risk=15, leverage=50, day=15, week=15)
    ready.signal()
    [d] = ready.approver.run_once()
    assert order_plan(d).valid_until == d.at + APPROVED_FOR < d.proposal.expires_at
    late = d.model_copy(update={"at": d.proposal.expires_at - timedelta(seconds=30)})
    assert order_plan(late).valid_until == d.proposal.expires_at


def test_drill_turns_cover_both_pairs_and_both_sides():
    got = [drill.turn(BAR + timedelta(hours=i))[1:] for i in range(4)]
    assert len(set(got)) == 4 and all(a[1] is not b[1] for a, b in zip(got, got[1:], strict=False))
    ids = {drill.turn(BAR + timedelta(minutes=i))[0] for i in range(120)}
    assert len(ids) == 2


@pytest.mark.parametrize("over", [
    {}, {"min_notional": D(5)}, {"market_step_size": D("0.05")}, {"market_min_qty": D("0.2")}])
@pytest.mark.parametrize("price", ["1546.22", "1000", "4999.99", "87.31"])
def test_drill_size_is_the_smallest_the_exchange_takes(price, over):
    r, p = rules(TEST, ETH).model_copy(update=over), D(price)
    qty, step = drill.smallest_qty(r, p), max(r.step_size, r.market_step_size)

    def fits(q):
        return q >= max(r.min_qty, r.market_min_qty) and q * p >= r.min_notional * D("1.1")
    assert fits(qty) and not fits(qty - step)
    assert qty % r.step_size == qty % r.market_step_size == 0


def test_strategy_names_are_the_ones_in_the_demo_list():  # DEC-88
    names = {breakout.STRATEGY, reversal.STRATEGY, day_range.STRATEGY}
    assert names == registry.DEMO_ONLY == set(registry.RUNNING) == set(rotation.ORDER)
    assert names == {"breakout-1", "reversal-1", "range-1"}


def test_flash_crash_through_a_drill_stop(rig):
    rig.run(5)
    [(symbol, qty)] = rig.held.items()
    rig.ex.go(symbol, str(rig.ex.price[symbol] * (D("0.9") if qty > 0 else D("1.1"))))
    rig.run(12)
    t = rig.bot.view().history[0]
    assert t.reason == Why.STOP_HIT and t.result < 0 and rig.ex.flat


def test_exchange_with_a_different_side(sqlite_file_repo, monkeypatch):
    monkeypatch.setattr(drill, "NEEDED", 0)
    rig = BotRig(sqlite_file_repo, DemoExchange())
    rig.save()
    rig.signal(side=Side.SHORT)
    rig.run(12, approve=True)
    assert rig.held[ETH] < 0 and rig.ex.worst_naked < 0.3
    rig.ex.go(ETH, "1640")
    rig.run(30)
    assert rig.ex.flat and rig.book[-1].pnl < -14
