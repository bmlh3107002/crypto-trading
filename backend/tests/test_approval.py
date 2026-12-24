"""GĐ5 bước 6 — RSK-04 (case 5-C46 … 5-C58): cổng duyệt lệnh.

Nguồn đọc (nến, giá, nhận định) là giả; sổ rủi ro, Safety, hồ sơ và bảng quyết định là thật."""

from __future__ import annotations

import random
import threading
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

import crypto_trading
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import SafetyState, Side, SourceStatus, Timeframe, TradingMode
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.decision import Decision, Outcome, Veto
from crypto_trading.contracts.market_view import MarketState, MarketView
from crypto_trading.contracts.risk_ledger import Cap, LedgerEvent, LedgerKind
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.contracts.strategy import (
    EntryProblem,
    StrategyResult,
    TradeProposal,
    proposal_id,
)
from crypto_trading.ingestion.live import Quote
from crypto_trading.notify import orders, texts
from crypto_trading.orchestrator import approver as approver_module
from crypto_trading.orchestrator.approver import ApprovalSources, Approver, strategy_results
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.risk import approval, policy
from crypto_trading.risk.approval import MAX_EVAL, Facts, judge
from crypto_trading.risk.sizing import Refusal, size_order
from crypto_trading.safety.entry_gate import BlockReason, EntryBlock
from crypto_trading.safety.supervisor import LossLockedError, SafetySupervisor
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.storage.risk_profile import RiskProfileStore
from crypto_trading.storage.schema import trade_decisions
from crypto_trading.strategy import breakout, registry
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_market_facts import TEST, rules

BTC, ETH = "BTCUSDT", "ETHUSDT"
BAR = datetime(2026, 12, 23, 4, tzinfo=UTC)  # thứ Tư, 11:00 giờ VN
SEC, MIN, H4 = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=4)
OK = SourceStatus.HEALTHY
#: Giá đóng, SL, ATR, khoảng lệch cho phép.
NUMBERS = {ETH: ("1545", "1463.153", "41", "20"), BTC: ("47215.1", "45895.8026", "659.6487", "300")}
#: Tính tay: 84,842406 (khoảng giá) + 1,504118043 (phí hai đầu) + 1,546539246 (funding dự phòng).
UNIT = D("87.893063289")
QUOTES = {ETH: ("1546.22", "1546.23"), BTC: ("47230.1", "47230.2")}


def offer(symbol=ETH, side=Side.LONG, bar=BAR, strategy="v9", stop=None, wait=30 * SEC):
    close, low, atr, drift = map(D, NUMBERS[symbol])
    s = side.sign
    return TradeProposal(
        proposal_id=proposal_id(strategy, symbol, bar), strategy=strategy, symbol=symbol, side=side,
        bar_close=bar, created_at=bar + wait, expires_at=bar + 60 * MIN, close=close,
        level=close - s * 5, atr=atr, stop=D(stop) if stop else close - s * (close - low),
        max_drift=drift)


def result(symbol=ETH, p: TradeProposal | None = None, *, bar=BAR, strategy="v9", at=None,
           status=OK, signal="same") -> StrategyResult:
    at = at or (p.created_at if p else bar + 30 * SEC)
    good = status is OK
    n = (D(1), D(1), D(1), D(1)) if good else (None,) * 4
    return StrategyResult(
        strategy=strategy, symbol=symbol, timeframe=Timeframe.H4, as_of=bar, computed_at=at,
        expires_at=bar + H4 + 2 * MIN, status=status, reasons=() if good else ("GAP",),
        close=n[0], atr=n[1], channel_high=n[2], channel_low=n[3],
        signal=(p.side if p else None) if signal == "same" else signal, proposal=p)


def view(symbol=ETH, at=BAR + 30 * SEC, until=BAR + 62 * MIN, usable=True) -> MarketView:
    base = {"view_id": "a" * 40, "version": "view-1", "symbol": symbol, "computed_at": at,
            "quality_flags": (), "inputs": (), "risk_flags": ()}
    if not usable:
        return MarketView(**base, usable=False, reasons=("TECHNICAL:STALE",), expires_at=None,
                          data_quality=0, state=None)
    return MarketView(**base, usable=True, reasons=(), expires_at=until, data_quality=1,
                      state=MarketState(bar_close=BAR, regime="TREND", recent_direction="UP",
                                        near_threshold=False, h1_trend="UP",
                                        higher_timeframes="ALIGNED"))


@dataclass
class World:
    """Mọi thứ đều cho phép; test đổi từng cái."""
    repo: object
    t: datetime = BAR + MIN
    results: list = field(default_factory=lambda: [result(BTC), result(ETH, offer())])
    view: object = view
    blocks: list = field(default_factory=list)
    mode: TradingMode = TradingMode.PAPER
    clock_ok: bool = True
    quotes: dict = field(default_factory=lambda: {
        s: (Quote(BAR, D(b), D(a)), OK) for s, (b, a) in QUOTES.items()})
    rules: dict = field(default_factory=lambda: {s: rules(TEST, s) for s in (BTC, ETH)})
    kw: dict = field(default_factory=lambda: {
        "passed": frozenset({"v9"}), "running": ("v9",), "executor": True})
    capital: str | None = "1000"

    def __post_init__(self):
        now = lambda: self.t  # noqa: E731
        self.ledger = RiskLedger(self.repo, clock=now)
        self.safety = SafetySupervisor(self.repo, "test", clock=now,
                                       loss_lock=self.ledger.loss_lock)
        self.store = DecisionStore(self.repo)
        self.version = 0
        early, self.t = self.t, BAR - 3 * 24 * 60 * MIN  # Chủ nhật tuần trước
        self.resume()
        if self.capital:
            self.profile(self.capital)
        self.t = early
        self.boot()

    def boot(self):
        self.approver = Approver(self.repo, self.ledger, ApprovalSources(
            results=lambda name, at: [r for r in self._get(self.results) if r.strategy == name],
            view=lambda s, at: self._get(self.view)(s), blocks=lambda: self._get(self.blocks),
            safety=lambda: self.safety.state, mode=lambda: self.mode,
            clock_ok=lambda: self.clock_ok, quote=lambda s: self._get(self.quotes[s]),
            profile=lambda: next(iter(RiskProfileStore(self.repo).history(1)), None),
            rules=lambda s: self.rules[s]), clock=lambda: self.t, **self.kw)

    @staticmethod
    def _get(x):
        if isinstance(x, Exception):
            raise x
        return x

    def resume(self):
        self.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user")

    def profile(self, capital, percent="2", leverage=30, day=5, week=10):
        self.version = RiskProfileStore(self.repo).save(
            RiskSettings(paper_capital=capital, risk_percent=percent, max_leverage=leverage,
                         daily_loss_percent=day, weekly_loss_percent=week),
            after=self.version, at=self.t, actor="user").version

    def lose(self, pnl, n):
        """Một lệnh thua đã đóng, trước tín hiệu đang xét."""
        back, self.t = self.t, BAR - 60 * MIN + n * MIN
        for amount in [D(pnl)]:
            self.ledger.reserve(f"{n:040x}", BTC, Side.LONG, self.ledger.budget().allowed)
            self.ledger.close(f"{n:040x}", amount)
        self.t = back

    def go(self) -> Decision | None:
        got = self.approver.run_once()
        assert len(got) <= 1, got
        return got[0] if got else None

    @property
    def rows(self) -> int:
        with self.repo.engine.connect() as c:
            return c.execute(select(func.count()).select_from(trade_decisions)).scalar()


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def w(request):
    return World(request.getfixturevalue(request.param))


@pytest.fixture
def s(sqlite_file_repo):
    return World(sqlite_file_repo)


# --- 5-C46: duyệt --------------------------------------------------------------------------------


def test_approved_with_hand_computed_size(w):
    # Tính tay như ở test_orders_notice: lỗ một ETH 87,893063 → 20 USDT mua được 0,227 ETH, đòn bẩy
    # x11 (x12 thì giá thanh lý quá gần SL).
    d = w.go()
    assert (d.outcome, d.reasons, d.price, d.need) == (Outcome.APPROVED, (), D("1546.23"), None)
    o = d.order
    assert (o.symbol, o.side, o.qty, o.stop, o.leverage) == (ETH, Side.LONG, D("0.227"),
                                                             D("1463.16"), 11)
    assert o.loss_at_stop == D("0.227") * UNIT
    (e,) = w.ledger.events()
    assert (e.kind, e.trade_id, e.symbol, e.side) == (LedgerKind.RESERVE, offer().proposal_id, ETH,
                                                      Side.LONG)
    assert e.risk == D("19.95172537") and e.risk >= o.loss_at_stop
    assert w.ledger.budget().held == e.risk
    assert (d.policy_version, d.profile_version, d.max_leverage) == ("risk-policy-4", 1, 30)


def test_short_uses_the_bid(w):
    w.results = [result(BTC), result(ETH, offer(side=Side.SHORT))]
    d = w.go()
    assert (d.outcome, d.price, d.order.side) == (Outcome.APPROVED, D("1546.22"), Side.SHORT)
    assert d.order.stop == D("1626.84")  # 1626,847 làm tròn về phía giá vào


def test_order_size_follows_the_money_left(w):  # 5-C46, DEC-60
    w.lose("-20", 1)
    d = w.go()
    assert d.budget.allowed == D("19.6") and d.order.qty == D("0.222")  # 19,6 / 87,893 = 0,22299
    assert d.order.loss_at_stop <= D("19.6")


def test_stored_decision_is_enough_to_compute_again(w):  # 5-C57
    d = w.go()
    kept = w.store.latest([d.proposal.proposal_id])[d.proposal.proposal_id]
    assert kept == d
    again = size_order(side=kept.proposal.side, entry=kept.price, stop=kept.order.stop,
                       risk_budget=kept.budget.allowed, available=kept.budget.equity,
                       max_leverage=kept.max_leverage, costs=policy.COSTS, rules=kept.rules,
                       table=WEB_TABLES[kept.proposal.symbol])
    assert again == kept.order and kept.view.usable_at(kept.at)


# --- 5-C47: thiếu bất cứ thứ gì cũng từ chối -----------------------------------------------------


def put(**kw):
    def fn(w: World):
        for k, v in kw.items():
            setattr(w, k, v(w) if callable(v) and k != "view" else v)
    return fn


def quote_of(bid, ask, status=OK):
    q = None if bid is None else Quote(BAR, D(bid), D(ask))
    return put(quotes=lambda w: w.quotes | {ETH: (q, status)})


def wiring(**kw):
    return put(kw=lambda w: w.kw | kw)


def also(*args, **kw):
    return put(results=lambda w: [*w.results, result(ETH, *args, **kw)])


LATER = BAR + 40 * SEC
BREAK = {
    "STRATEGY_NOT_PASSED": wiring(passed=frozenset({"v8"})),
    "NO_EXECUTOR": wiring(executor=False),
    "MODE_NOT_PAPER": put(mode=TradingMode.SHADOW),
    "SAFETY:PAUSED": lambda w: w.safety.pause("USER_PAUSE", trigger_source="t", actor="user"),
    "SAFETY:HALTED": lambda w: w.safety.halt("KILL_SWITCH", trigger_source="t", actor="user"),
    "CLOCK_BAD": put(clock_ok=False),
    "BLOCKED:CALENDAR_HIGH": put(blocks=[EntryBlock(BlockReason.CALENDAR_HIGH)]),
    "BLOCKED:DELIST": put(blocks=[EntryBlock(BlockReason.DELIST, ETH)]),
    "BLOCKED:GATE_ERROR": put(blocks=[EntryBlock(BlockReason.GATE_ERROR)]),
    "NO_VIEW": put(view=lambda s: view(s, usable=False)),
    "NO_VIEW:hết hạn": put(view=lambda s: view(s, until=BAR + MIN)),
    "NO_VIEW:tương lai": put(view=lambda s: view(s, at=BAR + MIN + SEC)),
    "SIGNAL_CHANGED": also(at=LATER),
    "SIGNAL_CHANGED:đổi chiều": also(offer(side=Side.SHORT, wait=40 * SEC)),
    "SIGNAL_CHANGED:nến hỏng": also(at=LATER, status=SourceStatus.MISSING),
    "NO_PRICE": quote_of(None, None, SourceStatus.MISSING),
    "NO_PRICE:đứng": quote_of(*QUOTES[ETH], SourceStatus.STALE),
    "PRICE:BACK_INSIDE": quote_of("1539", "1540"),
    "PRICE:TOO_FAR": quote_of("1565", "1565.01"),
    "NO_RULES": put(rules=lambda w: w.rules | {ETH: None}),
    "NO_MARGIN_TABLE": wiring(tables={BTC: WEB_TABLES[BTC]}),
    "SIZE:SYMBOL_BLOCKED": put(rules=lambda w: w.rules | {
        ETH: w.rules[ETH].model_copy(update={"status": "SETTLING"})}),
}


def code(name):
    head, _, tail = name.partition(":")
    return name if tail.isupper() else head


@pytest.mark.parametrize("name", BREAK)
def test_each_missing_piece_refuses_alone(s, name):
    BREAK[name](s)
    s.boot()
    d = s.go()
    assert (d.outcome, d.reasons) == (Outcome.REFUSED, (code(name),))
    assert s.ledger.events() == []  # không giữ chỗ


def test_no_profile_is_never_replaced_by_a_default(sqlite_file_repo):  # 5-C15
    w = World(sqlite_file_repo, capital=None)
    d = w.go()
    assert (d.reasons, d.order, d.budget, d.profile_version) == (("NO_PROFILE",), None, None, None)


def test_block_on_the_other_pair_does_not_matter(s):
    s.blocks = [EntryBlock(BlockReason.SPREAD_WIDE, BTC)]
    assert s.go().outcome is Outcome.APPROVED


def test_same_block_twice_is_one_reason(s):
    s.blocks = [EntryBlock(BlockReason.CALENDAR_UNKNOWN)] * 3
    assert s.go().reasons == ("BLOCKED:CALENDAR_UNKNOWN",)


def test_every_reason_is_listed_at_once(s):  # 5-C48
    names = ["STRATEGY_NOT_PASSED", "NO_EXECUTOR", "MODE_NOT_PAPER", "SAFETY:HALTED", "CLOCK_BAD",
             "BLOCKED:DELIST", "NO_VIEW", "SIGNAL_CHANGED", "PRICE:TOO_FAR", "NO_RULES"]
    for n in names:
        BREAK[n](s)
    s.boot()
    d = s.go()
    assert d.reasons == tuple(names) and d.order is None


def test_every_veto_has_a_test_or_is_named_here():
    mine = {code(b).partition(":")[0] for b in BREAK}
    elsewhere = {"NO_PROFILE", "LOSS_LOCK", "OTHER_PAIR", "OTHER_PAIR_UNKNOWN", "TRADE_OPEN",
                 "NO_ROOM", "TOO_SLOW", "DRILLING", "NOT_TURN"}
    assert mine | elsewhere == {v.value for v in Veto}


def test_dashboard_can_say_every_reason():
    src = Path(crypto_trading.__file__).parents[3] / "frontend/src/i18n/vi.ts"
    if not src.exists():
        pytest.skip("không có mã nguồn giao diện (chạy trong Docker)")
    block = src.read_text(encoding="utf-8").split("\n  decision: {\n")[1].split("\n  },\n")[0]
    words = {v.value for v in Veto} - {"BLOCKED"} | {r.value for r in Refusal} | {
        p.value for p in EntryProblem} | {"PAUSED", "HALTED"}
    assert not {w for w in words if f" {w}: " not in block}


# --- 5-C49: ghi và lặp lại -----------------------------------------------------------------------


def test_writes_only_when_the_answer_changes_then_approves_once(w):
    w.clock_ok = False
    assert w.go().reasons == ("CLOCK_BAD",)
    w.t += 5 * SEC
    assert w.go() is None and w.rows == 1  # vẫn lý do đó: không ghi thêm
    w.blocks = [EntryBlock(BlockReason.SPREAD_WIDE, ETH)]
    assert w.go().reasons == ("CLOCK_BAD", "BLOCKED:SPREAD_WIDE")
    w.clock_ok, w.blocks = True, []
    w.t += 5 * SEC
    assert w.go().outcome is Outcome.APPROVED  # hết lý do trong hạn thì được vào
    for _ in range(3):
        w.t += 5 * SEC
        assert w.go() is None
    w.boot()  # khởi động lại
    assert w.go() is None
    assert (w.rows, len(w.ledger.events())) == (3, 1)


def test_restart_does_not_repeat_the_same_refusal(w):
    w.clock_ok = False
    w.go()
    w.boot()
    assert w.go() is None and w.rows == 1


def test_not_before_created_not_after_expired(s):
    s.t = BAR + 29 * SEC
    assert s.go() is None and s.rows == 0
    s.t = BAR + 60 * MIN
    assert s.go() is None and s.rows == 0
    s.t = BAR + 60 * MIN - SEC
    assert s.go().outcome is Outcome.APPROVED


def test_revised_candle_keeps_the_first_proposal(w):
    # Sàn sửa nến, tính lại vẫn ra tín hiệu mua nhưng SL khác: giữ bản tạo đầu tiên.
    w.results.append(result(ETH, offer(stop="1400", wait=40 * SEC)))
    d = w.go()
    assert (d.outcome, d.order.stop) == (Outcome.APPROVED, D("1463.16"))


def test_released_trade_is_not_entered_again(w):
    d = w.go()
    w.ledger.release(d.proposal.proposal_id, "ORDER_REJECTED")
    w.t += MIN
    assert w.go() is None and w.ledger.budget().held == 0


# --- 5-C50, 5-C51: một lệnh một lúc, nhường ETH ---------------------------------------------------


def test_same_bar_picks_eth_only(w):
    w.results = [result(BTC, offer(BTC)), result(ETH, offer(ETH))]
    got = {d.proposal.symbol: d for d in w.approver.run_once()}
    assert got[ETH].outcome is Outcome.APPROVED
    assert got[BTC].reasons == ("OTHER_PAIR", "TRADE_OPEN")
    assert len(w.ledger.events()) == 1


def test_btc_stays_out_even_when_eth_cannot_enter(s):
    # Bài kiểm v1 tính đúng như vậy: ETH có tín hiệu thì bỏ BTC, dù ETH không vào được.
    s.results = [result(BTC, offer(BTC)), result(ETH, offer(ETH))]
    s.blocks = [EntryBlock(BlockReason.SPREAD_WIDE, ETH)]
    got = {d.proposal.symbol: d.reasons for d in s.approver.run_once()}
    assert got == {ETH: ("BLOCKED:SPREAD_WIDE",), BTC: ("OTHER_PAIR",)}


def test_btc_waits_until_eth_is_known(w):
    w.results = [result(BTC, offer(BTC))]
    assert w.go().reasons == ("OTHER_PAIR_UNKNOWN",)
    w.results.append(result(ETH, bar=BAR - H4))  # mới có nến trước
    assert w.go() is None
    w.results.append(result(ETH, status=SourceStatus.MISSING))  # xét không được: vẫn là chưa biết
    assert w.go() is None
    w.results.append(result(ETH))
    d = w.go()
    assert (d.outcome, d.order.symbol) == (Outcome.APPROVED, BTC)


def test_eth_does_not_wait_for_btc(s):
    s.results = [result(ETH, offer())]
    assert s.go().outcome is Outcome.APPROVED


def test_other_strategy_does_not_count_as_the_other_pair(s):
    s.results = [result(BTC, offer(BTC)), result(ETH),
                 result(ETH, offer(strategy="v8"), strategy="v8")]
    assert s.go().outcome is Outcome.APPROVED


def test_signal_during_a_trade_is_dropped_for_good(w):
    w.t = BAR - MIN
    w.ledger.reserve("f" * 40, BTC, Side.LONG, D(5))
    w.t = BAR + MIN
    assert w.go().reasons == ("TRADE_OPEN",)
    w.t = BAR + 2 * MIN
    w.ledger.close("f" * 40, D(3))
    w.t = BAR + 3 * MIN
    assert w.go() is None  # lệnh cũ đã đóng, tín hiệu ra lúc còn lệnh thì vẫn bỏ
    nxt = BAR + H4
    w.t = nxt + MIN
    w.results += [result(BTC, bar=nxt), result(ETH, offer(bar=nxt), bar=nxt)]
    w.view = lambda s: view(s, at=nxt + 30 * SEC, until=nxt + 62 * MIN)
    assert w.go().outcome is Outcome.APPROVED


@pytest.mark.parametrize("filled", [True, False])
def test_trade_that_ended_before_the_signal_does_not_matter(s, filled):
    s.t = BAR - MIN
    s.ledger.reserve("f" * 40, BTC, Side.LONG, D(5))
    if filled:
        s.ledger.close("f" * 40, D(-1))
    else:
        s.ledger.release("f" * 40, "ORDER_REJECTED")
    s.t = BAR + MIN
    assert s.go().outcome is Outcome.APPROVED


def facts(w, p, **over) -> Facts:
    return replace(Facts(
        passed=True, on_turn=True, executor=True, mode=TradingMode.PAPER,
        safety=SafetyState.ACTIVE,
        clock_ok=True, blocks=(), view=view(p.symbol), results=(result(p.symbol, p),), ledger=(),
        price=D(QUOTES[p.symbol][1]), rules=w.rules[p.symbol], tables=WEB_TABLES,
        profile=RiskProfileStore(w.repo).history(1)[0], budget=w.ledger.budget()), **over)


def test_results_of_another_strategy_never_count(s):
    p, now = offer(BTC), BAR + MIN
    theirs = result(ETH, offer(strategy="v8"), strategy="v8")
    mine = (result(BTC, p), theirs)
    assert judge(p, facts(s, p, results=mine), started=now, now=now).reasons == (
        "OTHER_PAIR_UNKNOWN",)
    ok = facts(s, p, results=(*mine, result(ETH)))
    assert judge(p, ok, started=now, now=now).outcome is Outcome.APPROVED


def test_the_users_big_numbers_do_not_reach_the_bot(w):  # CL-C75, DEC-87
    back, w.t = w.t, BAR - 2 * 24 * 60 * MIN
    w.profile("1000", percent="100", leverage=125, day=100, week=100)
    w.t = back
    d = w.go()
    b = d.budget
    assert (d.outcome, d.profile_version, d.max_leverage) == (Outcome.APPROVED, 2, 30)
    assert (b.per_trade, b.open_left, b.day.limit, b.week.limit) == (20, 20, 50, 100)
    assert d.order.loss_at_stop <= 20 and d.order.leverage <= 30


def test_margin_is_checked_against_the_money_left(w):
    # x1, SL gần: ký quỹ khoảng 1.038 USDT. Đã nhập 1.000 nhưng lãi 100 nên đủ.
    w.t = BAR - 60 * MIN
    w.profile("1000", percent="1.9", leverage=1)
    w.ledger.reserve("f" * 40, BTC, Side.LONG, D(5))
    w.ledger.close("f" * 40, D(100))
    w.t = BAR + MIN
    w.results = [result(BTC), result(ETH, offer(stop="1520"))]
    d = w.go()
    assert (d.outcome, d.order.leverage) == (Outcome.APPROVED, 1)
    assert 1000 < d.order.margin < 1100


# --- 5-C52, 5-C53: gần chạm mức, hết chỗ (DEC-59, DEC-63) -----------------------------------------


def losses(w, *amounts):
    for n, a in enumerate(amounts, 1):
        w.lose(a, n)


def test_near_the_limit_the_order_shrinks(w):
    losses(w, "-19", "-19")  # mức ngày 50, còn 12
    d = w.go()
    assert (d.outcome, d.budget.limited_by, d.budget.allowed) == (Outcome.APPROVED, Cap.DAY, 12)
    assert d.order.qty == D("0.136") and d.order.loss_at_stop <= 12  # 12 / 87,893 = 0,1365


def test_no_room_left_today_counts_as_hitting_the_limit(w):
    # ETH Testnet: tối thiểu 20 USDT → 0,013 ETH, có thể lỗ 1,1426 USDT. Ngày chỉ còn 1.
    losses(w, "-19", "-19", "-11")
    assert w.safety.state is SafetyState.ACTIVE and w.ledger.budget().allowed == 1
    d = w.go()
    assert (d.reasons, d.need) == (("NO_ROOM",), D("0.013") * UNIT)
    b = w.ledger.budget()
    assert (b.lock.by, b.lock.no_room, b.allowed) == (Cap.DAY, True, 0)
    assert b.lock.until == datetime(2026, 12, 24, tzinfo=UTC)  # 7 giờ sáng mai giờ VN
    last = w.safety.last()
    assert (last.to_state, last.reason_code, last.trigger_source) == (
        SafetyState.PAUSED, "DAILY_LOSS_NO_ROOM", "risk-ledger")
    assert "trong ngày không đủ" in texts.reason(last.reason_code)
    with pytest.raises(LossLockedError):
        w.resume()
    assert len(w.ledger.trades()) == 3  # dòng dừng không phải là một lệnh
    w.t = datetime(2026, 12, 24, 0, 0, 1, tzinfo=UTC)
    assert w.safety.state is SafetyState.PAUSED and w.ledger.budget().lock is None
    w.resume()
    assert w.safety.state is SafetyState.ACTIVE


def test_no_room_this_week(w):
    # Tuần: lỗ 99 trên mức 100, trải từ thứ Hai; hôm nay mới lỗ 9 nên không phải do ngày.
    for day, pnl in enumerate(["-45", "-45", "-9"], 21):
        w.t = datetime(2026, 12, day, 2, tzinfo=UTC)
        w.ledger.reserve(f"{day:040x}", BTC, Side.LONG, D(1))
        w.ledger.close(f"{day:040x}", D(pnl))
    w.t = BAR + MIN
    assert w.go().reasons == ("NO_ROOM",)
    lock = w.ledger.budget().lock
    assert (lock.by, lock.until) == (Cap.WEEK, datetime(2026, 12, 28, tzinfo=UTC))
    assert w.safety.last().reason_code == "WEEKLY_LOSS_NO_ROOM"


@pytest.mark.parametrize("before", [(), ("-1.5",)])
def test_capital_too_small_is_not_a_loss_limit(sqlite_file_repo, before):
    # Vốn 50: mỗi lệnh được lỗ 1 USDT, luôn nhỏ hơn 1,1426. Sang ngày mới cũng vậy nên không khóa.
    w = World(sqlite_file_repo, capital="50")
    losses(w, *before)
    d = w.go()
    assert d.reasons == ("SIZE:BUDGET_TOO_SMALL",) and d.need > d.budget.per_trade
    assert w.safety.state is SafetyState.ACTIVE and w.ledger.budget().lock is None


def test_no_room_does_not_lock_when_something_else_already_refuses(s):
    # Chiến lược hỏng mà khóa được bot thì sai: chỉ khóa khi đó là lý do duy nhất.
    losses(s, "-19", "-19", "-11")
    s.kw["passed"] = frozenset()
    s.boot()
    assert s.go().reasons == ("STRATEGY_NOT_PASSED", "NO_ROOM")
    assert s.safety.state is SafetyState.ACTIVE and s.ledger.budget().lock is None


def test_ledger_never_stops_on_a_known_trade_or_without_losses(w):
    p = offer()
    assert not w.ledger.stop_if_no_room(p.proposal_id, ETH, Side.LONG, D(5))  # chưa lỗ gì
    w.lose("-48.5", 1)
    assert not w.ledger.stop_if_no_room(f"{1:040x}", ETH, Side.LONG, D(5))  # mã đã có trong sổ
    assert not w.ledger.stop_if_no_room(p.proposal_id, ETH, Side.LONG, D("1.5"))  # vừa đủ chỗ
    assert not w.ledger.stop_if_no_room(p.proposal_id, ETH, Side.LONG, D(25))  # quá 2 % vốn
    assert w.ledger.stop_if_no_room(p.proposal_id, ETH, Side.LONG, D("1.50000001"))
    assert not w.ledger.stop_if_no_room(p.proposal_id, ETH, Side.LONG, D(5))  # đã khóa rồi
    assert [e.kind.value for e in w.ledger.events()] == ["RESERVE", "CLOSE", "STOP"]


def test_raised_capital_without_a_loss_is_not_a_hit(w):
    # Đầu ngày vốn 100, lãi 0,01 rồi nâng vốn lên 10.000: mức của ngày vẫn theo 100 (DEC-60) nên chỉ
    # còn 5,01 dù chưa lỗ. Lệnh không vừa thì bỏ, nhưng không phải là đã chạm mức lỗ.
    w.t = BAR - 60 * MIN
    w.profile("100")
    w.t += MIN
    w.ledger.reserve("f" * 40, BTC, Side.LONG, D(1))
    w.ledger.close("f" * 40, D("0.01"))
    w.t += MIN
    w.profile("10000")
    w.t = BAR + MIN
    b = w.ledger.budget()
    assert (b.day.left, b.limited_by) == (D("5.01"), Cap.DAY) and b.per_trade > 200
    assert not w.ledger.stop_if_no_room(offer().proposal_id, ETH, Side.LONG, D(6))
    assert w.ledger.budget().lock is None and w.safety.state is SafetyState.ACTIVE


def test_locked_day_is_named(s):
    losses(s, "-50")
    d = s.go()
    assert d.reasons == ("SAFETY:PAUSED", "LOSS_LOCK") and d.order is None


# --- 5-C54: đổi giữa chừng, tranh nhau, máy sập ---------------------------------------------------


def halt_before_saving(w, monkeypatch, act):
    keep = RiskLedger.reserve

    def reserve(self, *a, **k):
        act()
        return keep(self, *a, **k)
    monkeypatch.setattr(RiskLedger, "reserve", reserve)


def test_halt_pressed_while_deciding_wins(w, monkeypatch):
    halt_before_saving(w, monkeypatch, lambda: w.safety.halt(
        "KILL_SWITCH", trigger_source="dashboard", actor="user"))
    assert w.go() is None
    assert (w.rows, w.ledger.events()) == (0, [])
    assert w.go().reasons == ("SAFETY:HALTED",)


def test_profile_changed_while_deciding(w, monkeypatch):
    halt_before_saving(w, monkeypatch, lambda: w.profile("2000", leverage=5)
                       if w.version == 1 else None)
    assert w.go() is None and w.ledger.events() == []
    d = w.go()
    assert (d.outcome, d.profile_version, d.max_leverage) == (Outcome.APPROVED, 2, 5)
    assert d.order.leverage <= 5


def test_money_taken_while_deciding(w, monkeypatch):
    halt_before_saving(w, monkeypatch, lambda: monkeypatch.undo() or w.ledger.reserve(
        "e" * 40, BTC, Side.LONG, D(5)))
    assert w.go() is None  # sổ từ chối: hết chỗ
    assert [e.trade_id for e in w.ledger.events()] == ["e" * 40] and w.rows == 0


def test_crash_between_the_two_rows_leaves_neither(w, monkeypatch):
    def boom(conn, d):
        raise OSError
    monkeypatch.setattr(DecisionStore, "add", staticmethod(boom))
    assert w.approver.run_once() == []
    monkeypatch.undo()
    assert (w.rows, w.ledger.events()) == (0, [])
    assert w.go().outcome is Outcome.APPROVED


def test_two_gates_at_once_approve_one(pg_repo):
    w = World(pg_repo)
    gates, out = [], []
    for _ in range(4):
        w.boot()
        gates.append(w.approver)
    start = threading.Barrier(4)

    def run(g):
        start.wait()
        out.extend(g.run_once())
    ts = [threading.Thread(target=run, args=(g,)) for g in gates]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [d.outcome for d in out].count(Outcome.APPROVED) == 1  # chỉ một nơi được đi đặt lệnh
    assert len(w.ledger.events()) == 1
    with w.repo.engine.connect() as c:
        n = c.execute(select(func.count()).select_from(trade_decisions).where(
            trade_decisions.c.outcome == "APPROVED")).scalar()
    assert n == 1


def test_database_allows_one_approval_per_proposal(w):
    d = w.go()
    with pytest.raises(IntegrityError):
        w.store.write(d.model_copy(update={"decision_id": "dc_khac"}))


@pytest.mark.parametrize("what", ["view", "blocks", "quotes"])
def test_source_that_throws_means_no_order(s, what):
    err = OperationalError("x", {}, Exception())
    setattr(s, what, {ETH: err, BTC: err} if what == "quotes" else err)
    assert s.approver.run_once() == [] and s.ledger.events() == []


def test_one_broken_pair_does_not_stop_the_other(s):
    s.results = [result(BTC, offer(BTC)), result(ETH, offer(ETH))]
    s.quotes[ETH] = OperationalError("x", {}, Exception())
    assert [d.proposal.symbol for d in s.approver.run_once()] == [BTC]


def test_loop_survives_errors_and_stops(s, monkeypatch):
    monkeypatch.setattr(approver_module, "TICK", 0.01)
    calls, third = [], threading.Event()

    def broken():
        calls.append(1)
        if len(calls) >= 3:
            third.set()
        raise OperationalError("x", {}, Exception())
    monkeypatch.setattr(s.approver, "run_once", broken)
    s.approver.start()
    assert third.wait(5)  # lỗi ở nhịp trước không làm luồng chết
    s.approver.start()  # gọi lần nữa không mở luồng thứ hai
    assert sum(t.name == "ct-approver" for t in threading.enumerate()) == 1
    s.approver.stop()
    assert not any(t.name == "ct-approver" for t in threading.enumerate())


# --- 5-C55: chậm, đồng hồ lùi ---------------------------------------------------------------------


@pytest.mark.parametrize("took,ok", [(timedelta(0), True), (MAX_EVAL, True),
                                     (MAX_EVAL + timedelta(microseconds=1), False),
                                     (-timedelta(microseconds=1), False)])
def test_numbers_read_too_long_ago_are_not_used(s, took, ok):
    def slow(symbol):
        s.t += took
        return view(symbol)
    s.view = slow
    d = s.go()
    assert (d.outcome is Outcome.APPROVED, d.reasons) == (ok, () if ok else ("TOO_SLOW",))


def test_view_expires_while_deciding(s):
    def slow(symbol):
        s.t += 2 * SEC
        return view(symbol, until=BAR + MIN + SEC)
    s.view = slow
    assert s.go().reasons == ("NO_VIEW",)


def test_expires_while_deciding(s):
    s.t = BAR + 60 * MIN - SEC

    def slow(symbol):
        s.t += 2 * SEC
        return view(symbol)
    s.view = slow
    assert s.go().reasons == ("PRICE:EXPIRED",)


# --- 5-C56: hợp đồng dữ liệu, ngẫu nhiên ----------------------------------------------------------


def test_contract_rejects_an_approval_that_breaks_a_rule(s):
    d = s.go()
    raw = d.model_dump()
    Decision.model_validate(raw)
    late = {"at": BAR + 61 * MIN}
    poor = {"budget": raw["budget"] | {"allowed": D(1)}}
    for bad in ({"reasons": ("X",)}, {"order": None}, {"budget": None}, poor, late,
                {"safety": "PAUSED"}, {"mode": "SHADOW"}, {"price": D("1546.24")},
                {"view": view(BTC).model_dump()}, {"view": view(usable=False).model_dump()},
                {"outcome": "REFUSED"}):
        with pytest.raises(ValidationError):
            Decision.model_validate(raw | bad)


def test_ledger_stop_row_must_say_which_limit():
    row = {"trade_id": "a" * 40, "kind": "STOP", "at": BAR, "symbol": ETH, "side": "LONG",
           "risk": 1}
    assert LedgerEvent(**row, day_stop=True).pnl is None
    for bad in ({}, {"day_stop": True, "pnl": D(-1)}, {"week_stop": True, "reason": "X"}):
        with pytest.raises(ValidationError):
            LedgerEvent(**row, **bad)


def test_random_mixes_name_exactly_what_is_wrong(s):
    """2.000 tổ hợp: danh sách lý do luôn bằng đúng những gì đã làm hỏng; duyệt khi và chỉ khi không
    hỏng gì."""
    rng, p = random.Random(6), offer()
    now, good = BAR + MIN, facts(s, p)
    breaks = {
        "STRATEGY_NOT_PASSED": {"passed": False}, "NO_EXECUTOR": {"executor": False},
        "MODE_NOT_PAPER": {"mode": TradingMode.LIVE}, "SAFETY:HALTED": {
            "safety": SafetyState.HALTED}, "CLOCK_BAD": {"clock_ok": False},
        "BLOCKED:MAINTENANCE": {"blocks": ("MAINTENANCE",)},
        "NO_VIEW": {"view": view(usable=False)}, "SIGNAL_CHANGED": {"results": ()},
        "NO_PRICE": {"price": None}, "NO_RULES": {"rules": None}, "NO_MARGIN_TABLE": {"tables": {}},
        "NO_PROFILE": {"profile": None}}
    seen = 0
    for _ in range(2000):
        bad = [k for k in breaks if rng.random() < 0.12]
        change = {}
        for k in bad:
            change |= breaks[k]
        d = judge(p, replace(good, **change), started=now, now=now)
        assert set(d.reasons) == set(bad)
        assert (d.outcome is Outcome.APPROVED) == (not bad)
        seen += not bad
    assert 200 < seen < 700


# --- 5-C58: bản đang chạy thật --------------------------------------------------------------------


def test_only_the_play_money_bot_can_be_approved():
    """Tiền thật chưa có chiến lược nào đạt; app chỉ mở cổng khi đã dựng được bot sàn demo."""
    assert registry.PASSED == frozenset() and registry.enabled() == frozenset()
    assert registry.RUNNING == ("breakout-1", "reversal-1", "range-1")
    assert orders.PASSED is registry.PASSED
    src = (Path(crypto_trading.__file__).parent / "api/app.py").read_text(encoding="utf-8")
    assert src.count("executor=") == 1 and "passed=" not in src
    assert "executor=bot is not None, demo=bot is not None" in src


def test_failed_strategy_is_refused_even_if_listed(s):
    s.kw = {"passed": frozenset({"breakout-1"}), "running": ("breakout-1",), "executor": True}
    s.results = [result(ETH, offer(strategy="breakout-1"), strategy="breakout-1")]
    s.boot()
    assert s.go().reasons == ("STRATEGY_NOT_PASSED",)


def real_row(repo):
    p = offer(strategy=breakout.STRATEGY)
    r = result(ETH, p, strategy=breakout.STRATEGY)
    jobs = JobLogStore(repo)
    jobs.write(JobRow("j1", "e1", breakout.JOB, breakout.STRATEGY, JobState.SUCCEEDED, 1,
                      p.created_at + SEC, None, r.model_dump(mode="json")))
    return p, r, jobs


@pytest.mark.parametrize("ok", [True, False])
def test_app_reads_the_clock_monitor(pg_repo, ok):
    real_row(pg_repo)
    auth = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    monitor = SimpleNamespace(snapshot=SimpleNamespace(signing_allowed=ok))
    app = create_app(pg_repo, auth, binance_env="TESTNET", clock=lambda: BAR + MIN,
                     clock_monitor=monitor)
    (d,) = app.state.approver.run_once()
    assert ("CLOCK_BAD" in d.reasons) is not ok


def test_app_decides_on_real_rows_and_the_dashboard_shows_it(pg_repo):
    p, r, jobs = real_row(pg_repo)
    assert strategy_results(jobs, breakout.STRATEGY, BAR + MIN) == [r]
    auth = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(pg_repo, auth, binance_env="TESTNET", clock=lambda: BAR + MIN)
    (d,) = app.state.approver.run_once()
    assert d.reasons[:5] == ("STRATEGY_NOT_PASSED", "NO_EXECUTOR", "SAFETY:PAUSED", "CLOCK_BAD",
                             "BLOCKED:CALENDAR_UNKNOWN")
    assert {"NO_VIEW", "NO_PRICE", "NO_RULES", "NO_PROFILE"} <= set(d.reasons)
    c = TestClient(app, base_url=URL)
    assert c.get("/api/strategy").status_code == 401
    c.post("/api/auth/login", json={"password": PASSWORD}, headers={"origin": URL})
    body = c.get("/api/strategy").json()
    assert list(body["decisions"]) == [p.proposal_id] == [h["proposal_id"] for h in body["history"]]
    assert body["decisions"][p.proposal_id]["reasons"] == list(d.reasons)


def test_slowest_allowed_matches_the_entry_gate():
    from crypto_trading.safety import entry_gate
    assert approval.MAX_EVAL == entry_gate.MAX_EVAL
