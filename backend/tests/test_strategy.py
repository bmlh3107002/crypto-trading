"""GĐ5 — STR-02: chiến lược v1 (phá vỡ 20 nến H4), đề xuất lệnh, API (case 5-C20..C27)."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from crypto_trading.api.app import create_app
from crypto_trading.api.strategy import router
from crypto_trading.common.enums import BinanceEnv, Side, SourceStatus, Timeframe
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.candle import Candle, CandleFlag
from crypto_trading.contracts.strategy import (
    EntryProblem,
    StrategyResult,
    TradeProposal,
    proposal_id,
)
from crypto_trading.ingestion.candles import Series
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import JobRow, JobRunner, JobState
from crypto_trading.orchestrator.replay import replay
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.strategy import breakout
from crypto_trading.strategy.breakout import JOB, STRATEGY, evaluate, strategy_handler, trail
from tests.test_auth import HASH, URL
from tests.test_candles import row

H4, MIN, SEC = timedelta(hours=4), timedelta(minutes=1), timedelta(seconds=1)
T = datetime(2026, 12, 22, 12, tzinfo=UTC)  # giờ đóng của nến cuối
NOW = T + 30 * SEC
LONG, SHORT = Side.LONG, Side.SHORT
N = 500


def bar(i, close, high="101", low="99", *, n=N, end=T, **over):
    """Nến thứ ``i`` trong ``n`` nến, nến cuối đóng lúc ``end``."""
    t = end - (n - i) * H4
    return Candle(**{
        "env": "MAINNET", "symbol": "BTCUSDT", "timeframe": "4h", "open_time": t, "revision": 0,
        "open": "100", "high": high, "low": low, "close": close, "volume": "10",
        "quote_volume": "1000", "trades": 5, "taker_buy_volume": "4",
        "taker_buy_quote_volume": "400", "ingested_at": t + H4, "available_at": t + H4} | over)


def quiet(n=N, **kw):
    """Đi ngang: mỗi nến 99–101, biên độ 2 → ATR đúng bằng 2."""
    return [bar(i, "100.5" if i % 2 else "100", n=n, **kw) for i in range(n)]


def ending(*last, n=N):
    rows = quiet(n)
    return rows[:-len(last)] + [bar(n - len(last) + k, *x, n=n) for k, x in enumerate(last)]


UP, DOWN = ("103", "104", "100"), ("97", "100", "96")


def run(rows, now=NOW, symbol="BTCUSDT") -> StrategyResult:
    return evaluate(rows, symbol=symbol, now=now)


# --- luật vào -------------------------------------------------------------------------------------

def test_long_by_hand():
    # ATR = (13 × 2 + 4) / 14 = 2,14285714. SL = 103 − 2 ATR. Lệch tối đa = 0,5 ATR.
    r = run(ending(UP))
    assert (r.close, r.atr, r.channel_high, r.channel_low, r.signal) == (
        103, D("2.14285714"), 101, 99, LONG)
    p = r.proposal
    assert (p.side, p.level, p.close, p.stop, p.max_drift) == (
        LONG, 101, 103, D("98.71428572"), D("1.07142857"))
    assert (p.bar_close, p.created_at, p.expires_at) == (T, NOW, T + 60 * MIN)
    assert (r.strategy, r.timeframe, r.as_of, r.expires_at) == (
        "breakout-1", Timeframe.H4, T, T + H4 + 2 * MIN)


def test_short_by_hand():
    p = run(ending(DOWN)).proposal
    assert (p.side, p.level, p.close, p.stop, p.max_drift) == (
        SHORT, 99, 97, D("101.28571428"), D("1.07142857"))


def test_numbers_are_the_ones_the_user_approved():  # DEC-40..42
    b = breakout
    assert (b.TIMEFRAME, b.WINDOW, b.ENTRY_BARS, b.EXIT_BARS, b.ATR_BARS, b.STOP_ATR, b.DRIFT_ATR,
            b.VALID_FOR) == (Timeframe.H4, 500, 20, 10, 14, 2, D("0.5"), timedelta(hours=1))


@pytest.mark.parametrize("last", [
    ("101", "101", "99"),  # đóng đúng bằng đỉnh
    ("99", "101", "99"),  # đóng đúng bằng đáy
    ("100.5", "110", "90"),  # quét cả hai đầu rồi đóng vào trong
])
def test_touching_the_channel_is_not_a_breakout(last):  # 5-C20
    r = run(ending(last))
    assert (r.status, r.signal, r.proposal) == (SourceStatus.HEALTHY, None, None)
    assert (r.channel_high, r.channel_low) == (101, 99)  # không tính chính nến đang xét


@pytest.mark.parametrize(("ago", "signal"), [(20, None), (21, LONG)])
def test_channel_is_exactly_the_20_candles_before(ago, signal):
    rows = ending(UP)
    rows[-1 - ago] = bar(N - 1 - ago, "100", "110")
    assert run(rows).signal is signal


def test_only_the_last_500_candles_matter():
    rows = ending(UP, n=N + 40)
    rows[0] = bar(0, "5000", "9000", "10", n=N + 40)
    assert run(rows) == run(rows[-N:])


def test_same_result_as_a_separate_calculation():
    rng, price, rows = random.Random(11), 40000.0, []
    n = 900
    for i in range(n):
        o, price = price, price * (1 + rng.gauss(0, 0.008))
        hi, lo = max(o, price) * (1 + rng.random() / 200), min(o, price) * (1 - rng.random() / 200)
        rows.append(bar(i, f"{price:.1f}", f"{hi + .1:.1f}", f"{lo - .1:.1f}", n=n,
                        open=f"{o:.1f}"))
    seen = {None: 0, LONG: 0, SHORT: 0}
    for end in range(N, n + 1):
        w = rows[end - N:end]
        r = run(w, w[-1].close_time + SEC)
        a = None
        trs = [max(float(c.high), float(p.close)) - min(float(c.low), float(p.close))
               for p, c in zip(w, w[1:], strict=False)]
        for k, tr in enumerate(trs):
            if k == 13:
                a = sum(trs[:14]) / 14
            elif k > 13:
                a += (tr - a) / 14
        c, past = w[-1].close, w[-21:-1]
        want = LONG if all(c > x.high for x in past) else (
            SHORT if all(c < x.low for x in past) else None)
        seen[want] += 1
        assert r.signal is want and float(r.atr) == pytest.approx(a, rel=1e-9)
        if want:
            assert float(abs(r.proposal.stop - c)) == pytest.approx(2 * a, rel=1e-9)
    assert min(seen.values()) >= 20, seen


# --- hạn 60 phút, giá lệch ------------------------------------------------------------------------

@pytest.mark.parametrize(("late", "has"), [(59 * MIN + 59 * SEC, True), (60 * MIN, False),
                                           (3 * timedelta(hours=1), False)])
def test_known_too_late_is_a_signal_without_a_proposal(late, has):  # 5-C21
    r = run(ending(UP), T + late)
    assert (r.status, r.signal, r.proposal is not None) == (SourceStatus.HEALTHY, LONG, has)


@pytest.mark.parametrize(("side", "price", "at", "want"), [
    (LONG, "103", NOW, None),
    (LONG, "104.07142857", NOW, None),  # đúng bằng mức lệch cho phép
    (LONG, "104.07142858", NOW, EntryProblem.TOO_FAR),
    (LONG, "101.92857143", NOW, None),
    (LONG, "101.92857142", NOW, EntryProblem.TOO_FAR),
    (LONG, "101", NOW, EntryProblem.BACK_INSIDE),
    (LONG, "50", NOW, EntryProblem.BACK_INSIDE),
    (LONG, "103", NOW - SEC, EntryProblem.NOT_YET_KNOWN),
    (LONG, "103", T + 60 * MIN - SEC, None),
    (LONG, "103", T + 60 * MIN, EntryProblem.EXPIRED),
    (SHORT, "97", NOW, None),
    (SHORT, "95.92857143", NOW, None),
    (SHORT, "95.92857142", NOW, EntryProblem.TOO_FAR),
    (SHORT, "99", NOW, EntryProblem.BACK_INSIDE),
    (SHORT, "150", NOW, EntryProblem.BACK_INSIDE),
])
def test_when_the_price_still_allows_an_entry(side, price, at, want):  # 5-C22
    p = run(ending(UP if side is LONG else DOWN)).proposal
    assert p.entry_problem(D(price), at) is want


def test_a_small_breakout_that_falls_back_is_refused_even_near_the_close():
    p = run(ending(("101.2", "101.3", "100"))).proposal
    assert p.entry_problem(D("101.01"), NOW) is None
    assert p.entry_problem(D("101"), NOW) is EntryProblem.BACK_INSIDE


# --- dữ liệu hỏng ---------------------------------------------------------------------------------

def frozen():
    rows = ending(UP)
    return [*rows[:100], *(bar(i, "100") for i in range(100, 104)), *rows[104:]]


BAD = {
    "NO_CANDLES": (lambda: [], NOW, SourceStatus.MISSING),
    "INSUFFICIENT_HISTORY": (lambda: ending(UP)[1:], NOW, SourceStatus.INVALID),
    "MISSING_CANDLES": (lambda: [bar(-1, "100"), *ending(UP)[:200], *ending(UP)[201:]], NOW,
                        SourceStatus.INVALID),
    "FROZEN_PRICE": (frozen, NOW, SourceStatus.INVALID),
    "STALE_INPUT": (lambda: ending(UP), T + H4 + 2 * MIN, SourceStatus.STALE),
}


@pytest.mark.parametrize("code", BAD)
def test_bad_candles_give_no_signal_and_no_numbers(code):  # 5-C23
    rows, now, status = BAD[code]
    r = run(rows(), now)
    assert (r.status, r.reasons) == (status, (code,))
    assert (r.signal, r.proposal, r.close, r.atr, r.channel_high, r.channel_low) == (None,) * 6


def test_the_result_holds_while_the_next_candle_is_only_a_little_late():
    assert run(ending(UP), T + H4 + 2 * MIN - SEC).status is SourceStatus.HEALTHY


def test_strange_candles_are_reported_but_still_used():
    rows = ending(UP)
    rows[-5] = bar(N - 5, "100", "101", "80", volume="0", quote_volume="0", taker_buy_volume="0",
                   taker_buy_quote_volume="0", flags=frozenset({CandleFlag.ZERO_VOLUME}))
    r = run(rows)
    assert (r.quality_flags, r.signal) == (("EXTREME_BAR", "ZERO_VOLUME"), LONG)


# --- contract -------------------------------------------------------------------------------------

def test_proposal_has_no_size_and_no_promise():
    assert set(TradeProposal.model_fields) == {
        "proposal_id", "strategy", "symbol", "side", "bar_close", "created_at", "expires_at",
        "close", "level", "atr", "stop", "max_drift"}


@pytest.mark.parametrize("over", [
    {"stop": D(103)}, {"stop": D(110)}, {"stop": D("101.95")},  # SL sai chiều / trong khoảng vào
    {"level": D(103)}, {"level": D(104)}, {"side": SHORT}, {"max_drift": D(5)}, {"stop": D(0)},
    {"created_at": T + 60 * MIN}, {"created_at": T - SEC}, {"expires_at": T},
    {"proposal_id": "x"}, {"symbol": "ETHUSDT"}, {"bar_close": T - H4}, {"strategy": "breakout-2"},
])
def test_wrong_proposals_cannot_exist(over):  # 5-C24
    p = run(ending(UP)).proposal
    with pytest.raises(ValidationError):
        p.model_copy(update=over)


@pytest.mark.parametrize("over", [
    {"signal": SHORT}, {"signal": None}, {"symbol": "ETHUSDT"}, {"as_of": T - H4},
    {"strategy": "x"}, {"computed_at": NOW + SEC}, {"computed_at": T - SEC, "proposal": None},
    {"expires_at": T, "proposal": None}, {"reasons": ("X",)}, {"atr": None},
    {"status": SourceStatus.STALE}, {"status": SourceStatus.STALE, "reasons": ("X",)},
    {"status": SourceStatus.STALE, "reasons": ("X",), "proposal": None, "close": None,
     "atr": None, "channel_high": None, "channel_low": None},
])
def test_wrong_results_cannot_exist(over):
    r = run(ending(UP))
    with pytest.raises(ValidationError):
        r.model_copy(update=over)


def test_one_id_per_strategy_symbol_and_candle():  # 5-C25
    a = run(ending(UP)).proposal
    again = run(ending(("103.5", "104", "100")), NOW + 5 * MIN).proposal  # sàn sửa nến
    other = {run(ending(UP), symbol="ETHUSDT").proposal.proposal_id,
             proposal_id(STRATEGY, "BTCUSDT", T + H4), proposal_id("breakout-2", "BTCUSDT", T)}
    assert a.proposal_id == again.proposal_id and a.proposal_id not in other and len(other) == 3


# --- dời SL ---------------------------------------------------------------------------------------

def test_trail_follows_the_last_10_candles_and_never_loosens():  # 5-C26
    rows = ending(UP)
    rows[-10] = bar(N - 10, "100", "101.7", "98.5")
    rows[-11] = bar(N - 11, "100", "150", "50")  # nến thứ 11: không tính
    assert trail(LONG, D(90), rows) == D("98.5") and trail(LONG, D("98.7"), rows) == D("98.7")
    assert trail(SHORT, D(120), rows) == 104 and trail(SHORT, D("103.5"), rows) == D("103.5")


def test_trail_keeps_the_stop_when_candles_are_missing():
    rows = quiet()
    assert trail(LONG, D(90), rows[-9:]) == 90 and trail(LONG, D(90), []) == 90
    assert trail(LONG, D(90), [*rows[-12:-4], *rows[-3:]]) == 90
    assert trail(LONG, D(90), rows[-10:]) == 99


# --- chạy qua bộ điều phối, kho thật --------------------------------------------------------------

S4 = Series(BinanceEnv.MAINNET, "BTCUSDT", Timeframe.H4)


def raw(k, close="100", high="101", low="99", *, end=T):
    """Nến đóng lúc ``end − k × 4 giờ``, dạng sàn trả."""
    return row(end - (k + 1) * H4, close=close, tf=Timeframe.H4, _2=high, _3=low)


@pytest.fixture
def world(pg_repo):
    store = CandleStore(pg_repo)
    store.ingest(S4, [raw(k, "100.5" if k % 2 else "100") for k in range(N + 5, 0, -1)],
                 server_time=T - H4 + SEC, ingested_at=T - H4 + 20 * SEC, backfill=True)
    store.ingest(S4, [raw(0, *UP)], server_time=T + SEC, ingested_at=T + 10 * SEC, backfill=False)
    return pg_repo, store


def tick(repo, now):
    events, jobs = EventLogStore(repo), JobLogStore(repo)
    runner = JobRunner(jobs, events, build_handlers(repo), clock=lambda: now)
    EventScanner(events, runner, clock=lambda: now).run_once()
    runner.run_once()
    got = jobs.latest([e.event_id for e in events.read(as_of=now, since=now - timedelta(days=2))])
    return sorted((r for r in got.values() if r.job_type == JOB), key=lambda r: r.at)


def test_new_h4_candle_makes_one_proposal_and_replays_identically(world):
    repo, _ = world
    (r,) = tick(repo, NOW)
    assert (r.version, r.state) == (STRATEGY, JobState.SUCCEEDED)
    o = StrategyResult.model_validate(r.result)
    assert o.proposal == run(ending(UP)).proposal and o.input["bars"] == N
    assert tick(repo, NOW + MIN) == [r]
    rep = replay(repo, build_handlers(repo), now=T + H4)
    assert rep.problems == [] and rep.jobs >= 1


def test_revised_candle_runs_again_with_the_same_id(world):
    repo, store = world
    (first,) = tick(repo, NOW)
    store.ingest(S4, [raw(0, "103.5", "104", "100")], server_time=T + 5 * MIN,
                 ingested_at=T + 5 * MIN, backfill=False)
    *_, second = tick(repo, T + 6 * MIN)
    a, b = (StrategyResult.model_validate(x.result) for x in (first, second))
    assert (a.close, b.close, b.input["revised"]) == (103, D("103.5"), 1)
    assert a.proposal.proposal_id == b.proposal.proposal_id
    h = strategy_handler(store)
    (e, *_) = EventLogStore(repo).read(as_of=NOW, since=T)
    assert h.run(e, NOW) == first.result  # bản sửa về sau không đổi kết quả đã có


def test_after_downtime_only_the_newest_candle_is_judged(world):
    repo, store = world
    end = T + 2 * H4
    store.ingest(S4, [raw(1, "100", end=end), raw(0, "100.5", end=end)], server_time=end + SEC,
                 ingested_at=end + 10 * SEC, backfill=False)
    (r,) = tick(repo, end + 30 * SEC)
    o = StrategyResult.model_validate(r.result)
    assert (o.as_of, o.signal) == (end, None)


@pytest.mark.parametrize("subject", ["MAINNET:BTCUSDT:1h", "MAINNET:BTCUSDT:1d",
                                     "TESTNET:BTCUSDT:4h", "MAINNET:XRPUSDT:4h"])
def test_other_candles_are_ignored(world, subject):
    repo, store = world
    tick(repo, NOW)
    h = strategy_handler(store)
    (e,) = EventLogStore(repo).read(as_of=NOW, since=T)
    assert h.wants(e) and h.wants(replace(e, subject="MAINNET:ETHUSDT:4h"))
    assert not h.wants(replace(e, subject=subject))
    assert not h.wants(replace(e, event_type=EventType.METRIC_UPDATED))


# --- API ------------------------------------------------------------------------------------------

class Rig:
    def __init__(self, repo):
        self.jobs, self.now, self.n = JobLogStore(repo), NOW, 0
        app = FastAPI()
        app.include_router(router(self.jobs, DecisionStore(repo), lambda: self.now))
        self.client = TestClient(app)

    def save(self, r: StrategyResult, *, version=STRATEGY):
        self.n += 1
        assert self.jobs.write(JobRow(f"j{self.n}", f"e{self.n}", JOB, version,
                                      JobState.SUCCEEDED, 1, r.computed_at, None,
                                      r.model_dump(mode="json")))

    def get(self):
        r = self.client.get("/api/strategy")
        assert r.status_code == 200
        return r.json()


@pytest.fixture
def x(pg_repo):
    return Rig(pg_repo)


def test_api_requires_login(pg_repo):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    with TestClient(create_app(pg_repo, cfg, clock=lambda: NOW, binance_env="TESTNET"),
                    base_url=URL) as c:
        assert c.get("/api/strategy").status_code == 401


def test_api_with_nothing_yet(x):
    d = x.get()
    assert (d["strategy"], d["validated"], d["history"], d["history_days"]) == (
        "breakout-1", False, [], 14)
    assert [(p["symbol"], p["status"], p["result"], p["open"]) for p in d["pairs"]] == [
        ("BTCUSDT", "MISSING", None, False), ("ETHUSDT", "MISSING", None, False)]


def test_api_proposal_closes_after_an_hour_and_goes_stale_after_the_next_candle(x):  # 5-C27
    x.save(run(ending(UP)))
    seen = []
    for at in (NOW, T + 60 * MIN - SEC, T + 60 * MIN, T + H4 + 2 * MIN - SEC, T + H4 + 2 * MIN):
        x.now = at
        p = x.get()["pairs"][0]
        seen.append((p["status"], p["open"]))
    assert seen == [("HEALTHY", True), ("HEALTHY", True), ("HEALTHY", False), ("HEALTHY", False),
                    ("STALE", False)]


def test_api_offers_nothing_when_the_clock_goes_back(x):
    x.save(run(ending(UP)))
    x.now = NOW - SEC
    p = x.get()["pairs"][0]
    assert (p["status"], p["open"]) == ("STALE", False)


def test_api_never_shows_an_older_signal_after_a_bad_result(x):
    x.save(run(ending(UP)))
    x.save(run(ending(UP)[1:], NOW + MIN))
    x.now = NOW + 2 * MIN
    p = x.get()["pairs"][0]
    assert (p["status"], p["open"], p["result"]["reasons"]) == (
        "INVALID", False, ["INSUFFICIENT_HISTORY"])


def test_api_history_has_one_line_per_candle_newest_first(x):
    def at(days, last=UP, *, late=30 * SEC, symbol="BTCUSDT"):
        end = T - timedelta(days=days)
        rows = quiet(end=end)[:-1] + [bar(N - 1, *last, end=end)]
        return run(rows, end + late, symbol)
    for r in (at(15), at(13), at(3, DOWN), at(2, ("100", "101", "99")),
              at(1), at(1, ("103.5", "104", "100"), late=5 * MIN), at(1, symbol="ETHUSDT")):
        x.save(r)
    x.save(at(0), version="breakout-0")
    got = [(p["symbol"], p["side"], p["bar_close"][:10], p["close"]) for p in x.get()["history"]]
    assert got == [("ETHUSDT", "LONG", "2026-12-21", "103"),
                   ("BTCUSDT", "LONG", "2026-12-21", "103"),
                   ("BTCUSDT", "SHORT", "2026-12-19", "97"),
                   ("BTCUSDT", "LONG", "2026-12-09", "103")]
