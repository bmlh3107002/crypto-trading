"""GĐ5 bước 5 — LED-01, LED-02 (case 5-C32 … 5-C45): sổ rủi ro, dừng theo ngày và tuần.

Số trong test tính tay. 21/12/2026 là thứ Hai; ngày mới bắt đầu 00:00 UTC = 7 giờ sáng VN."""

from __future__ import annotations

import random
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.risk_ledger import Cap, LedgerEvent, LedgerKind
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.notify import texts
from crypto_trading.risk import budget as rules
from crypto_trading.safety.supervisor import LossLockedError, SafetySupervisor
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.risk_ledger import (
    DAY_STOP,
    WEEK_STOP,
    LedgerConflict,
    LedgerRefusal,
    RiskLedger,
)
from crypto_trading.storage.risk_profile import RiskProfileStore
from crypto_trading.storage.schema import risk_ledger
from tests.test_auth import HASH, PASSWORD, URL, Clock

MON = datetime(2026, 12, 21, 3, tzinfo=UTC)
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def tid(n: int) -> str:
    return f"{n:040x}"


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def repo(request):
    return request.getfixturevalue(request.param)


class Desk:
    """Sổ, hồ sơ, Safety và một đồng hồ chỉnh tay được."""

    def __init__(self, repo: SqlRepository, capital="1000", percent="2") -> None:
        self.repo, self.t, self.n, self.version = repo, MON, 0, 0
        self.ledger = RiskLedger(repo, clock=lambda: self.t)
        self.safety = SafetySupervisor(repo, "test-1", clock=lambda: self.t,
                                       loss_lock=self.ledger.loss_lock)
        if capital:
            self.profile(capital, percent)

    def profile(self, capital, percent="2"):
        p = RiskProfileStore(self.repo).save(
            RiskSettings(paper_capital=capital, risk_percent=percent, max_leverage=30),
            after=self.version, at=self.t, actor="user")
        self.version = p.version

    def open(self, risk, symbol="BTCUSDT"):
        self.n += 1
        got = self.ledger.reserve(tid(self.n), symbol, Side.LONG, D(risk))
        return self.n if isinstance(got, LedgerEvent) else got

    def trade(self, pnl, risk=None):
        """Một lệnh mở rồi đóng. Không nói ``risk`` thì giữ chỗ đúng bằng mức đang được phép."""
        n = self.open(risk if risk is not None else self.b.allowed)
        assert isinstance(n, int), n
        return self.ledger.close(tid(n), D(pnl))

    @property
    def b(self):
        return self.ledger.budget()


@pytest.fixture
def desk(repo):
    d = Desk(repo)
    d.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user")
    d.t += HOUR
    return d


# --- mức còn được lỗ ------------------------------------------------------------------------------


def test_fresh_ledger_by_hand(desk):  # 5-C32
    b = desk.b
    assert (b.capital, b.realized, b.equity, b.per_trade) == (1000, 0, 1000, 20)
    assert (b.held, b.open_left, b.allowed, b.limited_by, b.lock) == (0, 20, 20, Cap.PER_TRADE,
                                                                      None)
    assert (b.day.base, b.day.limit, b.day.pnl, b.day.left) == (1000, 50, 0, 50)
    assert (b.week.base, b.week.limit, b.week.pnl, b.week.left) == (1000, 100, 0, 100)
    assert (b.day.start, b.day.until) == (datetime(2026, 12, 21, tzinfo=UTC),
                                          datetime(2026, 12, 22, tzinfo=UTC))
    assert (b.week.start, b.week.until) == (datetime(2026, 12, 21, tzinfo=UTC),
                                            datetime(2026, 12, 28, tzinfo=UTC))


def test_orders_shrink_with_the_money_and_near_the_daily_limit(desk):  # 5-C32, 5-C33
    # Lỗ 20 → vốn 980, lệnh tới 19,6. Lỗ tiếp 19,6 → vốn 960,4, đã lỗ 39,6; mức ngày 5 % của
    # 1.000 là 50 nên chỉ còn 10,4, dù 2 % vốn là 19,208.
    desk.trade("-20")
    assert (desk.b.equity, desk.b.allowed, desk.b.limited_by) == (980, D("19.6"), Cap.PER_TRADE)
    desk.trade("-19.6")
    b = desk.b
    assert (b.equity, b.per_trade, b.allowed) == (D("960.4"), D("19.208"), D("10.4"))
    assert (b.limited_by, b.day.pnl, b.day.left, b.lock) == (Cap.DAY, D("-39.6"), D("10.4"), None)
    assert desk.open("10.40000001") is LedgerRefusal.OVER_BUDGET
    assert isinstance(desk.open("10.4"), int)


def test_winning_grows_orders_and_the_room_of_the_day(desk):
    desk.trade("100")
    b = desk.b
    assert (b.equity, b.per_trade, b.day.limit, b.day.left) == (1100, 22, 50, 150)


def test_weekly_limit_binds_across_days(desk):  # 5-C33
    # Mỗi ngày lỗ 40: hết thứ Ba lỗ 80 trên mức tuần 100. Thứ Tư mức ngày mới là 5 % của 920 = 46,
    # 2 % vốn là 18,4, tuần còn 20 → lệnh đầu 18,4; lỗ xong thì tuần chỉ còn 1,6.
    for _ in range(2):
        for _ in range(4):
            desk.trade("-10", "10")
        desk.t += DAY
    b = desk.b
    assert (b.equity, b.day.base, b.day.limit, b.day.pnl) == (920, 920, 46, 0)
    assert (b.week.base, b.week.limit, b.week.left) == (1000, 100, 20)
    assert (b.allowed, b.limited_by) == (D("18.4"), Cap.PER_TRADE)
    desk.trade("-18.4")
    assert (desk.b.allowed, desk.b.limited_by) == (D("1.6"), Cap.WEEK)


def test_open_trades_count_as_if_already_lost(desk):  # 5-C34
    desk.trade("-20")
    desk.trade("-19.6")
    n = desk.open("4")
    b = desk.b
    assert (b.held, b.day.left, b.week.left, b.allowed) == (4, D("6.4"), D("56.4"), D("6.4"))
    desk.ledger.release(tid(n), "ORDER_REJECTED")
    assert (desk.b.held, desk.b.allowed, desk.b.realized) == (0, D("10.4"), D("-39.6"))


def test_both_symbols_share_two_percent(desk):  # 5-C34 (DEC-36)
    assert isinstance(desk.open("15"), int)
    b = desk.b
    assert (b.held, b.open_left, b.allowed, b.limited_by) == (15, 5, 5, Cap.OPEN)
    assert desk.open("5.01", "ETHUSDT") is LedgerRefusal.OVER_BUDGET
    assert isinstance(desk.open("5", "ETHUSDT"), int)
    assert desk.b.allowed == 0 and desk.open("0.01") is LedgerRefusal.OVER_BUDGET


def test_profile_percent_below_the_cap_still_leaves_room_for_two(repo):
    d = Desk(repo, percent="0.5")
    assert [isinstance(d.open("5"), int) for _ in range(5)] == [True] * 4 + [False]
    assert d.b.held == 20


def test_two_orders_at_once_cannot_share_the_same_room(pg_repo):  # 5-C34
    d, gate, got = Desk(pg_repo), threading.Barrier(8), []

    def go(i):
        ledger = RiskLedger(pg_repo, clock=lambda: MON)
        gate.wait()
        got.append(ledger.reserve(tid(i), "BTCUSDT", Side.LONG, D(6)))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    won = [g for g in got if isinstance(g, LedgerEvent)]
    assert len(got) == 8 and len(won) == 3 and d.b.held == 18
    assert set(got) - set(won) == {LedgerRefusal.OVER_BUDGET}


# --- dừng theo ngày / tuần ------------------------------------------------------------------------


def lose_the_day(desk):
    desk.trade("-20")
    desk.trade("-19.6")
    return desk.trade("-10.4")


def test_touching_the_daily_limit_pauses_and_locks_until_seven(desk):  # 5-C35, 5-C36
    assert desk.safety.state is SafetyState.ACTIVE
    e = lose_the_day(desk)  # đúng 50 = mức
    assert (e.day_stop, e.week_stop) == (True, False)
    last = desk.repo.last_safety()
    assert (last.to_state, last.reason_code, last.actor, last.trigger_source, last.at) == (
        SafetyState.PAUSED, "DAILY_LOSS_LIMIT", "system", "risk-ledger", desk.t)
    until = datetime(2026, 12, 22, tzinfo=UTC)
    b = desk.b
    assert (b.allowed, b.limited_by, b.lock.by, b.lock.until) == (0, Cap.DAY, Cap.DAY, until)
    assert desk.open("0.01") is LedgerRefusal.LOSS_LOCK

    for now in (desk.t, until - timedelta(microseconds=1)):
        desk.t = now
        with pytest.raises(LossLockedError):
            desk.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user",
                               reauthenticated=True)
    a = desk.repo.audit()[0]
    assert (a.action, a.outcome, a.payload) == ("safety.resume", "REJECTED",
                                                {"reason": "LOSS_LOCK_DAY"})
    desk.t = until  # sang ngày: hết khóa nhưng vẫn PAUSED tới khi bấm tay
    assert desk.b.lock is None and desk.safety.state is SafetyState.PAUSED
    assert (desk.b.day.limit, desk.b.allowed) == (D("47.5"), 19)  # 5 % và 2 % của 950
    desk.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user")
    assert desk.safety.allows_new_orders() and isinstance(desk.open("19"), int)


def test_telegram_can_say_why():
    assert "trong ngày" in texts.reason(DAY_STOP) and "trong tuần" in texts.reason(WEEK_STOP)


def test_one_cent_short_of_the_limit_does_not_stop(desk):  # 5-C35
    desk.trade("-20")
    desk.trade("-19.6")
    e = desk.trade("-10.39")
    assert not e.day_stop and desk.safety.state is SafetyState.ACTIVE
    assert (desk.b.lock, desk.b.allowed) == (None, D("0.01"))


def test_weekly_stop_lasts_until_monday(desk):  # 5-C35, 5-C36
    for pnl in ("-49", "-47"):
        desk.trade(pnl, "1")
        desk.t += DAY
    e = desk.trade("-4", "1")
    assert (e.day_stop, e.week_stop) == (False, True)
    assert desk.repo.last_safety().reason_code == "WEEKLY_LOSS_LIMIT"
    monday = datetime(2026, 12, 28, tzinfo=UTC)
    desk.t = monday - timedelta(microseconds=1)
    assert (desk.b.lock.by, desk.b.lock.until) == (Cap.WEEK, monday)
    assert desk.open("0.01") is LedgerRefusal.LOSS_LOCK
    with pytest.raises(LossLockedError):
        desk.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user")
    desk.t = monday
    assert desk.b.lock is None and desk.b.week.limit == 90


def test_day_and_week_together_lock_for_the_week(desk):
    e = desk.trade("-100", "1")
    assert (e.day_stop, e.week_stop, desk.b.lock.by) == (True, True, Cap.WEEK)
    assert desk.repo.last_safety().reason_code == "WEEKLY_LOSS_LIMIT"


def test_a_later_win_does_not_unlock_the_day(desk):  # 5-C37
    a, b = desk.open("10"), desk.open("10")
    desk.ledger.close(tid(a), D("-55"))
    assert desk.b.lock.by is Cap.DAY
    e = desk.ledger.close(tid(b), D("500"))
    assert not e.day_stop and desk.b.day.left > 0
    assert (desk.b.lock.by, desk.b.allowed) == (Cap.DAY, 0)


def test_a_small_win_after_the_stop_is_still_recorded(desk):  # 5-C37
    a, b = desk.open("10"), desk.open("10")
    desk.ledger.close(tid(a), D("-55"))
    e = desk.ledger.close(tid(b), D("1"))  # cả ngày vẫn lỗ 54
    assert (e.day_stop, e.week_stop, desk.b.day.pnl, desk.b.lock.by) == (False, False, -54,
                                                                         Cap.DAY)


def test_open_risk_alone_never_counts_as_touching(desk):  # 5-C35
    a, b = desk.open("10"), desk.open("10")
    e = desk.ledger.close(tid(a), D("-40"))  # còn 10, lệnh kia đang giữ đúng 10
    assert (desk.b.day.left, desk.b.allowed) == (0, 0)
    assert not e.day_stop and desk.b.lock is None and desk.safety.state is SafetyState.ACTIVE
    desk.ledger.close(tid(b), D("-10"))
    assert desk.b.lock.by is Cap.DAY


@pytest.mark.parametrize("state", [SafetyState.PAUSED, SafetyState.HALTED])
def test_already_stopped_stays_as_it_was_but_the_day_is_locked(desk, state):
    n = desk.open("20")
    kw = {"trigger_source": "dashboard", "actor": "user"}
    (desk.safety.halt if state is SafetyState.HALTED else desk.safety.pause)("BY_HAND", **kw)
    desk.ledger.close(tid(n), D("-50"))
    last = desk.repo.last_safety()
    assert (last.to_state, last.reason_code) == (state, "BY_HAND")
    with pytest.raises(LossLockedError):
        desk.safety.resume("USER_RESUME", reauthenticated=True, **kw)


def test_loss_and_stop_are_written_together_or_not_at_all(desk, monkeypatch):  # 5-C35
    n = desk.open("20")

    def boom(*_):
        raise OSError

    monkeypatch.setattr(desk.repo, "add_safety", boom)
    with pytest.raises(OSError):
        desk.ledger.close(tid(n), D("-50"))
    monkeypatch.undo()
    assert (desk.b.held, desk.b.realized, desk.safety.state) == (20, 0, SafetyState.ACTIVE)
    desk.ledger.close(tid(n), D("-50"))  # làm lại được
    assert desk.safety.state is SafetyState.PAUSED


def test_unreadable_ledger_never_reopens(desk, monkeypatch):
    desk.safety.pause("USER_PAUSE", trigger_source="dashboard", actor="user")

    def boom():
        raise OSError

    s = SafetySupervisor(desk.repo, "test-1", loss_lock=boom)
    with pytest.raises(OSError):
        s.resume("USER_RESUME", trigger_source="dashboard", actor="user")
    assert s.state is SafetyState.PAUSED


@pytest.mark.parametrize(("at", "day", "week"), [
    ("2026-12-21T00:00:00", "2026-12-21", "2026-12-21"),
    ("2026-12-27T23:59:59", "2026-12-27", "2026-12-21"),
    ("2026-12-28T00:00:00", "2026-12-28", "2026-12-28"),
    ("2027-01-01T12:00:00", "2027-01-01", "2026-12-28"),  # tuần vắt qua năm
    ("2028-02-29T01:00:00", "2028-02-29", "2028-02-28"),
])
def test_period_starts(at, day, week):  # 5-C38
    t = datetime.fromisoformat(at).replace(tzinfo=UTC)
    assert rules.day_start(t) == datetime.fromisoformat(day).replace(tzinfo=UTC)
    assert rules.week_start(t) == datetime.fromisoformat(week).replace(tzinfo=UTC)


def test_loss_belongs_to_the_day_it_was_closed(desk):  # 5-C38
    midnight = datetime(2026, 12, 22, tzinfo=UTC)
    a, b = desk.open("10"), desk.open("10")
    desk.t = midnight - timedelta(microseconds=1)
    desk.ledger.close(tid(a), D("-10"))
    assert desk.b.day.pnl == -10
    desk.t = midnight
    desk.ledger.close(tid(b), D("-7"))
    assert (desk.b.day.pnl, desk.b.day.base, desk.b.week.pnl) == (-7, 990, -17)


# --- đổi hồ sơ giữa kỳ ----------------------------------------------------------------------------


def test_raising_capital_after_a_loss_does_not_loosen_the_period(desk):  # 5-C39
    desk.trade("-20")
    desk.trade("-19.6")
    desk.profile("10000")
    b = desk.b
    assert (b.equity, b.per_trade, b.day.limit, b.week.limit) == (D("9960.4"), D("199.208"), 50,
                                                                  100)
    assert (b.allowed, b.limited_by) == (D("10.4"), Cap.DAY)
    desk.t += DAY  # sang ngày thì mức ngày theo vốn mới; mức tuần vẫn cũ
    assert (desk.b.day.limit, desk.b.week.limit) == (D("498.02"), 100)
    desk.t += 7 * DAY
    assert (desk.b.day.limit, desk.b.week.limit) == (D("498.02"), D("996.04"))


def test_raising_capital_does_not_open_a_locked_day(desk):  # 5-C39
    lose_the_day(desk)
    desk.t += HOUR
    desk.profile("100000")
    assert (desk.b.lock.by, desk.b.allowed) == (Cap.DAY, 0)


def test_lowering_capital_tightens_at_once(desk):  # 5-C39
    desk.trade("-20")
    desk.t += HOUR
    desk.profile("500")
    b = desk.b
    assert (b.equity, b.per_trade, b.day.limit, b.day.left) == (480, D("9.6"), 25, 5)
    desk.t += HOUR
    desk.profile("1000")  # nâng lại trong ngày: vẫn theo mức thấp nhất
    assert desk.b.day.limit == 25


def test_capital_typed_wrong_before_any_trade_can_be_fixed(repo):  # 5-C39
    d = Desk(repo, capital="100")
    d.t += HOUR
    d.profile("1000")
    assert (d.b.day.limit, d.b.week.limit, d.b.allowed) == (50, 100, 20)
    d.t += HOUR
    d.trade("-20")  # có lệnh rồi thì số gõ nhầm trước đó vẫn không tính
    assert (d.b.day.limit, d.b.week.limit) == (50, 100)


# --- máy sập, gọi lặp, số lạ ----------------------------------------------------------------------


def test_held_risk_survives_a_crash_and_never_expires(desk):  # 5-C40
    desk.open("20")
    desk.t += 30 * DAY
    again = RiskLedger(desk.repo, clock=lambda: desk.t)
    assert (again.budget().held, again.budget().allowed) == (20, 0)
    assert [t.trade_id for t in again.trades()] == [tid(1)]


def test_repeating_the_same_call_changes_nothing(desk):  # 5-C40
    led, args = desk.ledger, (tid(1), "BTCUSDT", Side.LONG, D(20))
    a = led.reserve(*args)
    desk.t += HOUR
    assert led.reserve(*args) == a and desk.b.held == 20  # không giữ hai lần
    c = led.close(tid(1), D("-3.5"))
    desk.t += HOUR
    assert led.close(tid(1), D("-3.5")) == c and desk.b.realized == D("-3.5")
    assert [e.kind for e in led.events()] == [LedgerKind.RESERVE, LedgerKind.CLOSE]
    led.reserve(tid(2), "BTCUSDT", Side.LONG, D(1))
    r = led.release(tid(2), "ORDER_EXPIRED")
    assert led.release(tid(2), "ORDER_EXPIRED") == r and len(led.events()) == 4


def test_contradicting_the_ledger_is_refused(desk):  # 5-C41
    led = desk.ledger
    led.reserve(tid(1), "BTCUSDT", Side.LONG, D(10))
    for args in ((tid(1), "BTCUSDT", Side.LONG, D(9)), (tid(1), "ETHUSDT", Side.LONG, D(10)),
                 (tid(1), "BTCUSDT", Side.SHORT, D(10))):
        with pytest.raises(LedgerConflict):
            led.reserve(*args)
    led.close(tid(1), D(5))
    with pytest.raises(LedgerConflict):
        led.reserve(tid(1), "BTCUSDT", Side.LONG, D(10))  # đã xong: không được gửi lại lệnh này
    with pytest.raises(LedgerConflict):
        led.close(tid(1), D(6))
    with pytest.raises(LedgerConflict):
        led.release(tid(1), "ORDER_EXPIRED")
    led.reserve(tid(2), "BTCUSDT", Side.LONG, D(1))
    led.release(tid(2), "ORDER_EXPIRED")
    with pytest.raises(LedgerConflict):
        led.close(tid(2), D(0))
    for call in (lambda: led.close(tid(9), D(1)), lambda: led.release(tid(9), "ORDER_EXPIRED")):
        with pytest.raises(LedgerConflict):
            call()
    assert len(led.events()) == 4 and desk.b.realized == 5


def test_loss_beyond_the_plan_is_recorded_in_full(desk):  # 5-C42
    desk.trade("-73.25", "20")  # giá nhảy qua SL
    assert (desk.b.equity, desk.b.day.left, desk.b.lock.by) == (D("926.75"), 0, Cap.DAY)


def test_no_money_left_means_no_orders(desk):  # 5-C43
    desk.trade("-1000", "20")
    desk.t += 14 * DAY
    b = desk.b
    assert (b.equity, b.per_trade, b.day.limit, b.allowed, b.lock) == (0, 0, 0, 0, None)
    assert desk.open("0.01") is LedgerRefusal.OVER_BUDGET
    desk.profile("900")
    assert (desk.b.equity, desk.b.allowed) == (-100, 0)


def test_clock_going_back_does_not_forget_a_loss(desk):  # 5-C44
    lose_the_day(desk)
    at = desk.t
    desk.t -= 3 * DAY
    assert desk.b.lock.by is Cap.DAY and desk.b.at == at
    assert desk.open("1") is LedgerRefusal.LOSS_LOCK


def test_close_while_the_clock_is_behind_keeps_the_order_of_time(desk):  # 5-C44
    n = desk.open("20")
    at = desk.t
    desk.t -= 2 * DAY
    assert desk.ledger.close(tid(n), D("-20")).at == at
    assert desk.b.day.pnl == -20


def test_without_a_profile_nothing_is_allowed(repo):  # 5-C45
    d = Desk(repo, capital=None)
    assert (d.b, d.ledger.loss_lock(), d.ledger.trades()) == (None, None, [])
    assert d.open("1") is LedgerRefusal.NO_PROFILE


@pytest.mark.parametrize("risk", [D(0), D(-1), D("NaN"), D("Infinity"), D("-Infinity"), 1.5, "5"])
def test_nonsense_amounts_are_never_written(desk, risk):  # 5-C45
    with pytest.raises((ArithmeticError, ValidationError, AttributeError)):
        desk.ledger.reserve(tid(1), "BTCUSDT", Side.LONG, risk)
    desk.open("1")
    if risk not in (0, -1):
        with pytest.raises((ArithmeticError, ValidationError, AttributeError)):
            desk.ledger.close(tid(1), risk)
    assert [e.kind for e in desk.ledger.events()] == [LedgerKind.RESERVE]


@pytest.mark.parametrize("trade", ["", "abc", tid(1).upper().replace("1", "G"), tid(1) + "0"])
def test_bad_trade_id_is_never_written(desk, trade):
    with pytest.raises(ValidationError):
        desk.ledger.reserve(trade, "BTCUSDT", Side.LONG, D(1))
    assert desk.ledger.events() == []


def test_rounding_is_never_in_our_favour(desk):
    n = desk.open("1.000000001")
    assert desk.ledger.events()[-1].risk == D("1.00000001")
    assert desk.ledger.close(tid(n), D("-0.000000001")).pnl == D("-0.00000001")
    n = desk.open("1")
    assert desk.ledger.close(tid(n), D("0.999999999")).pnl == D("0.99999999")


@pytest.mark.parametrize("over", [
    {"mode": "LIVE"}, {"kind": "ADJUST"}, {"side": "BOTH"}, {"risk": 0}, {"pnl": 1},
    {"profile_version": None}, {"reason": "X"}, {"kind": "CLOSE", "profile_version": None},
    {"kind": "RELEASE", "profile_version": None},
])
def test_database_refuses_nonsense_too(pg_repo, over):
    row = {"mode": "PAPER", "trade_id": tid(1), "kind": "RESERVE", "at": MON, "symbol": "BTCUSDT",
           "side": "LONG", "risk": 1, "pnl": None, "day_stop": False, "week_stop": False,
           "profile_version": 1, "reason": None}
    with pg_repo.engine.begin() as conn:
        conn.execute(insert(risk_ledger).values(**row | {"trade_id": tid(2)}))
    with pytest.raises(IntegrityError), pg_repo.engine.begin() as conn:
        conn.execute(insert(risk_ledger).values(**row | over))


def test_database_keeps_one_start_and_one_end(pg_repo):
    base = {"mode": "PAPER", "trade_id": tid(1), "at": MON, "symbol": "BTCUSDT", "side": "LONG",
            "risk": 1, "day_stop": False, "week_stop": False}
    start = base | {"kind": "RESERVE", "profile_version": 1}
    close, release = base | {"kind": "CLOSE", "pnl": 1}, base | {"kind": "RELEASE", "reason": "X1"}
    with pg_repo.engine.begin() as conn:
        for row in (start, close):
            conn.execute(insert(risk_ledger).values(**row))
    for row in (start, close, release):
        with pytest.raises(IntegrityError), pg_repo.engine.begin() as conn:
            conn.execute(insert(risk_ledger).values(**row))


@pytest.mark.parametrize("over", [
    {"pnl": D(1)}, {"profile_version": None}, {"reason": "X1"}, {"day_stop": True},
    {"kind": "CLOSE", "profile_version": None, "pnl": D(1), "week_stop": True},
    {"kind": "CLOSE", "profile_version": None}, {"risk": D("0.000000001")}, {"risk": D("1e13")},
])
def test_event_must_make_sense(over):
    good = dict(trade_id=tid(1), kind="RESERVE", at=MON, symbol="BTCUSDT", side="LONG", risk=D(1),
                profile_version=1)
    LedgerEvent(**good)
    with pytest.raises(ValidationError):
        LedgerEvent(**good | over)


@pytest.mark.parametrize("seed", range(12))
def test_random_days_never_lose_more_than_planned(sqlite_file_repo, seed):
    """Lệnh nào cũng xin đúng mức tối đa và lỗ không quá phần đã giữ chỗ: không ngày nào lỗ quá 5 %,
    không tuần nào quá 10 % vốn đầu kỳ, dù thắng thua xen kẽ và lệnh vắt qua ngày."""
    rnd, d, held, money = random.Random(seed), Desk(sqlite_file_repo), {}, D(1000)
    d.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user")
    day = week = None
    for _ in range(120):
        d.t += timedelta(minutes=rnd.randint(1, 600))
        if (d.t.date(),) != day:
            day, day_money = (d.t.date(),), money
        if d.t.isocalendar()[:2] != week:
            week, week_money = d.t.isocalendar()[:2], money
        room = d.b.allowed
        if room > 0 and rnd.random() < .7:
            risk = room if rnd.random() < .6 else room / 3
            if isinstance(n := d.open(risk), int):
                held[n] = d.ledger.events()[-1].risk
        if held and rnd.random() < .7:
            n = rnd.choice(list(held))
            risk = held.pop(n)
            pnl = -risk if rnd.random() < .75 else risk * rnd.randint(-9, 25) / 10
            money += d.ledger.close(tid(n), pnl).pnl
        assert money - day_money >= -day_money * 5 / 100
        assert money - week_money >= -week_money * 10 / 100
        assert sum(held.values()) <= max(money, day_money) * 2 / 100 * D("1.1")
        assert d.b.equity == money


# --- API ------------------------------------------------------------------------------------------


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def client(repo, clock):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    with TestClient(create_app(repo, cfg, clock=clock, binance_env="TESTNET"), base_url=URL,
                    headers={"Origin": URL}) as c:
        assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
        yield c


def test_api_shows_the_ledger_and_refuses_to_reopen(client, repo, clock):  # 5-C36
    v = client.get("/api/risk").json()
    assert (v["budget"], v["trades"]) == (None, [])
    RiskProfileStore(repo).save(
        RiskSettings(paper_capital="1000", risk_percent="2", max_leverage=30), after=0, at=clock.t,
        actor="user")
    led = RiskLedger(repo, clock=clock)
    for n, pnl in ((1, "-20"), (2, "-19")):
        led.reserve(tid(n), "BTCUSDT", Side.LONG, D(pnl[1:]))
        clock.t += timedelta(minutes=1)
        led.close(tid(n), D(pnl))
    led.reserve(tid(3), "ETHUSDT", Side.SHORT, D(1))
    led.release(tid(3), "ORDER_REJECTED")
    led.reserve(tid(4), "ETHUSDT", Side.SHORT, D(5))
    v = client.get("/api/risk").json()
    assert D(v["budget"]["equity"]) == 961 and D(v["budget"]["allowed"]) == 6
    assert v["budget"]["limited_by"] == "DAY" and v["budget"]["lock"] is None
    assert [(t["trade_id"][-1], t["ended_at"] is None, t["pnl"], t["released"])
            for t in v["trades"]] == [("4", True, None, None), ("3", False, None, "ORDER_REJECTED"),
                                      ("2", False, "-19.00000000", None),
                                      ("1", False, "-20.00000000", None)]
    assert client.get("/api/safety").json()["loss_lock"] is None
    led.close(tid(4), D("-30"))
    s = client.get("/api/safety").json()
    assert s["loss_lock"]["by"] == "DAY" and s["state"] == "PAUSED"
    client.post("/api/auth/reauth", json={"password": PASSWORD})
    assert client.post("/api/safety", json={"action": "RESUME"}).status_code == 409
    assert client.post("/api/safety", json={"action": "HALT"}).status_code == 200
    clock.t += timedelta(days=1)
    client.post("/api/auth/login", json={"password": PASSWORD})
    client.post("/api/auth/reauth", json={"password": PASSWORD})
    assert client.post("/api/safety", json={"action": "RESUME"}).json()["state"] == "ACTIVE"


def test_trades_keep_every_open_one_and_only_recent_closed(desk):
    for _ in range(4):
        desk.trade("1", "1")
        desk.t += HOUR
    still = [desk.open("1") for _ in range(3)]
    got = desk.ledger.trades(limit=2)
    assert [t.trade_id for t in got] == [tid(n) for n in [*reversed(still), 4, 3]]
