"""FAST-01 (case 2-C01 … 2-C07): cổng mở lệnh mới theo lịch, bảo trì, lịch gỡ cặp."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from binance_gateway.errors import GatewayError
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, EconomicEvent, OfficialSource, Timeframe
from crypto_trading.common.time import to_epoch_ms
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion.candle_feed import (
    ALL_SERIES,
    CandleFeed,
    SeriesState,
    expected_open,
)
from crypto_trading.ingestion.live import LivePrices
from crypto_trading.ingestion.official_feed import (
    Job,
    OfficialFeed,
    check_status,
    maintenance_state,
)
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ingestion.sources import bea
from crypto_trading.ingestion.sources.base import CalendarEntry, SourceError
from crypto_trading.ingestion.sources.fed_news import SITE, NewsItem, is_policy
from crypto_trading.ingestion.volatility import VolatilityFeed
from crypto_trading.safety.entry_gate import (
    BlockReason,
    EntryGate,
    calendar_block,
    importance,
)
from crypto_trading.storage.market_facts import RulesStore
from crypto_trading.storage.official import CalendarRow, CalendarStore, NewsStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_calendar import DATES, ICS
from tests.test_live import DEPTH, MARK, put
from tests.test_market_facts import BTC, INFO, MAIN, TEST, change

ETH = "ETHUSDT"
R, E, S = BlockReason, EconomicEvent, OfficialSource
MIN, H, SEC = timedelta(minutes=1), timedelta(hours=1), timedelta(seconds=1)
#: Mốc thật: BEA công bố PCE + GDP lần 3 lúc 8:30 New York ngày 2026-12-23.
AT = datetime(2026, 12, 23, 13, 30, tzinfo=UTC)


def row(event=E.CPI, at=AT, all_day=False, removed=False, **detail) -> CalendarRow:
    return CalendarRow(S.BLS_CALENDAR, "k", 0, event, at, all_day, removed, detail, at - 99 * H)


# --- khoảng chặn ---------------------------------------------------------------------------------

@pytest.mark.parametrize("event,estimate,want", [
    (E.FOMC_STATEMENT, None, R.CALENDAR_HIGH), (E.FOMC_PRESS_CONFERENCE, None, R.CALENDAR_HIGH),
    (E.CPI, None, R.CALENDAR_HIGH), (E.NFP, None, R.CALENDAR_HIGH), (E.PCE, None, R.CALENDAR_HIGH),
    (E.GDP, "ADVANCE", R.CALENDAR_HIGH), (E.GDP, None, R.CALENDAR_HIGH),
    (E.GDP, "INITIAL", R.CALENDAR_HIGH), (E.GDP, "UPDATED", R.CALENDAR_HIGH),
    (E.PCE, "SECOND", R.CALENDAR_HIGH),
    (E.GDP, "SECOND", R.CALENDAR_MEDIUM), (E.GDP, "THIRD", R.CALENDAR_MEDIUM),
    (E.FOMC_MINUTES, None, R.CALENDAR_MEDIUM)])
def test_importance_table(event, estimate, want):
    assert importance(event, estimate) is want


@pytest.mark.parametrize("r,before,after,reason", [
    (row(), 15, 15, R.CALENDAR_HIGH), (row(E.FOMC_MINUTES), 5, 10, R.CALENDAR_MEDIUM),
    (row(E.GDP, estimate="THIRD"), 5, 10, R.CALENDAR_MEDIUM)])
def test_window_edges(r, before, after, reason):
    start, end = AT - before * MIN, AT + after * MIN
    assert calendar_block(r, start - SEC) is None
    first, last = calendar_block(r, start), calendar_block(r, end - SEC)
    assert first == last and (first.reason, first.until, first.symbol) == (reason, end, None)
    assert calendar_block(r, end) is None


@pytest.mark.parametrize("midnight,hours", [
    (datetime(2027, 1, 27, 5, tzinfo=UTC), 24),
    (datetime(2027, 3, 14, 5, tzinfo=UTC), 23),   # đổi sang giờ mùa hè
    (datetime(2027, 11, 7, 4, tzinfo=UTC), 25)])  # đổi về giờ mùa đông
def test_unknown_time_blocks_the_whole_new_york_day(midnight, hours):
    r = row(E.FOMC_STATEMENT, midnight, all_day=True, flags=["TIME_NOT_POSTED"])
    end = midnight + hours * H
    assert calendar_block(r, midnight - SEC) is None and calendar_block(r, end) is None
    b = calendar_block(r, end - SEC)
    assert calendar_block(r, midnight) == b
    assert (b.reason, b.until, b.event) == (R.CALENDAR_WHOLE_DAY, end, E.FOMC_STATEMENT)


def test_removed_event_does_not_block():
    assert calendar_block(replace(row(), removed=True), AT) is None


# --- cổng: nguồn thật (kho PostgreSQL), sàn giả --------------------------------------------------

class World:
    """Mọi thứ khỏe, không có tin: không có lý do chặn nào."""

    def __init__(self, repo):
        self.repo, self.now, self.active = repo, AT - 10 * H, True
        self.calendar, self.news = CalendarStore(repo), NewsStore(repo)
        self.maintenance, self.dead = False, set()
        self.info = {MAIN: INFO[MAIN], TEST: INFO[TEST]}
        clock = lambda: self.now  # noqa: E731
        self.feed = OfficialFeed(
            [Job(s, lambda now, s=s: self.load(s)) for s in (S.FED_CALENDAR, S.BEA_CALENDAR,
                                                             S.BLS_CALENDAR)]
            + [Job(S.FED_NEWS, lambda now: self.load(S.FED_NEWS), 10 * MIN, H)]
            + [Job(S.BINANCE_STATUS, lambda now: check_status(self, self.news, now), MIN, 5 * MIN)],
            clock=clock)
        self.rules = RulesFeed({e: type("X", (), {"exchange_info": lambda _, e=e: self.info[e]})()
                                for e in self.info}, RulesStore(repo), (BTC, ETH), clock=clock)
        self.live = LivePrices((BTC, ETH), clock=clock)
        self.silent: set[tuple[str, str]] = set()  # (cặp, loại tin) đang im
        self.candles = CandleFeed(None, None, clock=clock)
        self.bad_series: dict = {}
        self.asks: dict[str, str] = {}  # cặp → giá bán khác thường (giá mua 45795.40)
        self.funding = {BTC: "0.0001", ETH: "0.0001"}
        self.swing: dict[str, tuple[str, int]] = {}  # cặp → (giá cao, mấy nến trước)
        self.volatility = VolatilityFeed(self, (BTC, ETH), clock=clock)
        self.gate = EntryGate(self, self.calendar, self.news, self.feed, self.rules, self.live,
                              self.candles, self.volatility, (BTC, ETH), clock=clock)
        self.refresh()

    def allows_new_orders(self):  # công tắc Safety
        return self.active

    def load(self, source):
        if source in self.dead:
            raise SourceError("HTTP_503")
        return 0

    def system_maintenance(self):
        if isinstance(self.maintenance, Exception):
            raise self.maintenance
        return self.maintenance

    def klines(self, symbol, interval, *, start_ms, end_ms, limit):
        assert interval == "5m"
        high, ago = self.swing.get(symbol, ("100", 0))
        n = (end_ms - start_ms) // 300_000
        return [[t := start_ms + i * 300_000, "100", high if i == n - ago else "100", "100", "100",
                 "1", t + 299_999] for i in range(n + 1)]

    def refresh(self):
        for s in (S.FED_CALENDAR, S.BEA_CALENDAR, S.BLS_CALENDAR, S.FED_NEWS,
                  S.BINANCE_STATUS):
            self.feed._states[s] = replace(self.feed._states[s], next_at=None)
            self.feed.run_due(s)
        self.rules._next.clear()
        self.rules.run_due()
        self.volatility.run_due()
        self.tick()
        for s in ALL_SERIES:
            good = SeriesState(expected_open(self.now, s.timeframe))
            self.candles._set(s, self.bad_series.get((s.symbol, s.timeframe), good))

    def tick(self):
        for s in (BTC, ETH):
            for msg, kind in ((DEPTH, "depth5@500ms"), (MARK, "markPrice@1s")):
                if (s, kind[:4]) not in self.silent:
                    m = put(msg, ["E"], to_epoch_ms(self.now)) | {"s": s, "r": self.funding[s]}
                    if kind == "depth5@500ms" and s in self.asks:
                        m = put(m, ["a", 0, 0], self.asks[s])
                    self.live.handle(f"{s.lower()}@{kind}", m)

    def at(self, now):
        self.now = now
        self.refresh()
        return {(b.reason, b.symbol, b.event) for b in self.gate.blocks()}

    def allowed(self):
        return [s for s in (BTC, ETH) if self.gate.allows_new_orders(s)]


@pytest.fixture
def w(pg_repo):
    return World(pg_repo)


def test_all_clear_and_safety_switch(w):
    assert w.gate.blocks() == [] and w.allowed() == [BTC, ETH]
    assert not w.gate.allows_new_orders("PNUTUSDT")  # cặp ngoài danh sách
    w.active = False
    assert w.allowed() == [] and w.gate.blocks() == []


def test_real_bea_release_two_windows_at_once(w):
    get = {bea.ICS_URL: ICS, bea.DATES_URL: DATES}.__getitem__
    w.calendar.sync(S.BEA_CALENDAR, bea.collect(get, w.now), w.now)
    pce, gdp = (R.CALENDAR_HIGH, None, E.PCE), (R.CALENDAR_MEDIUM, None, E.GDP)
    assert w.at(AT - 15 * MIN - SEC) == set() and w.allowed() == [BTC, ETH]
    assert w.at(AT - 15 * MIN) == {pce} and w.allowed() == []
    assert w.at(AT - 5 * MIN) == {pce, gdp}
    assert w.at(AT + 10 * MIN) == {pce} and w.allowed() == []
    assert w.at(AT + 15 * MIN) == set() and w.allowed() == [BTC, ETH]


def test_rescheduled_release_moves_the_block(w):
    def sync(at):
        w.calendar.sync(S.BLS_CALENDAR, [CalendarEntry("CPI:x", E.CPI, at)], w.now)
    sync(AT)
    w.now += MIN
    sync(AT + 3 * H)
    assert w.at(AT) == set()
    assert w.at(AT + 3 * H) == {(R.CALENDAR_HIGH, None, E.CPI)}


def test_whole_day_still_blocks_in_the_last_hour_of_a_25_hour_day(w):
    midnight = datetime(2027, 11, 7, 4, tzinfo=UTC)
    w.calendar.sync(S.FED_CALENDAR, [CalendarEntry("f", E.FOMC_STATEMENT, midnight, True)], w.now)
    assert w.at(midnight + 25 * H - SEC) == {(R.CALENDAR_WHOLE_DAY, None, E.FOMC_STATEMENT)}


def test_dead_calendar_blocks_until_it_loads_again(w):
    w.dead = {S.BLS_CALENDAR}
    assert w.at(w.now + 26 * H) == set()  # còn trong 26 giờ của lần tải tốt
    unknown = {(R.CALENDAR_UNKNOWN, None, E.CPI), (R.CALENDAR_UNKNOWN, None, E.NFP)}
    assert w.at(w.now + SEC) == unknown and w.allowed() == []
    assert all(b.until is None for b in w.gate.blocks())
    w.dead = set()
    assert w.at(w.now + MIN) == set() and w.allowed() == [BTC, ETH]


def test_maintenance_and_unknown_maintenance_block(w):
    w.maintenance = True
    assert w.at(w.now + MIN) == {(R.MAINTENANCE, None, None)} and w.allowed() == []
    w.maintenance = False
    assert w.at(w.now + MIN) == set()
    w.maintenance = GatewayError("TIMEOUT")
    assert w.at(w.now + 5 * MIN) == set()
    assert w.at(w.now + SEC) == {(R.MAINTENANCE_UNKNOWN, None, None)} and w.allowed() == []


@pytest.mark.parametrize("env", [MAIN, TEST])
def test_delist_blocks_only_that_pair(w, env):
    w.info[env] = change(INFO[env], lambda s: s.update(deliveryDate=1798620600000))
    assert w.at(w.now + H) == {(R.DELIST, BTC, None)} and w.allowed() == [ETH]


@pytest.mark.parametrize("env", [MAIN, TEST])
def test_pair_not_trading_blocks_only_that_pair(w, env):
    w.info[env] = change(INFO[env], lambda s: s.update(status="SETTLING"))
    assert w.at(w.now + H) == {(R.PAIR_UNUSABLE, BTC, None)} and w.allowed() == [ETH]


def test_rules_too_old_block_every_pair(w):
    w.info = {MAIN: None, TEST: None}
    assert w.at(w.now + 2 * H) == set()
    assert w.at(w.now + SEC) == {(R.PAIR_UNUSABLE, BTC, None), (R.PAIR_UNUSABLE, ETH, None)}
    assert w.allowed() == []


# --- FAST-02: giá sống, nến -----------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["dept", "mark"])
def test_silent_price_stream_blocks_only_that_pair(w, kind):
    w.silent = {(BTC, kind)}
    w.now += 10 * SEC
    w.tick()
    assert w.gate.blocks() == [] and w.allowed() == [BTC, ETH]
    w.now += SEC
    w.tick()
    assert [(b.reason, b.symbol, b.until) for b in w.gate.blocks()] == [(R.PRICE_STALE, BTC, None)]
    assert w.allowed() == [ETH]
    w.silent = set()
    w.tick()
    assert w.gate.blocks() == []


def test_messages_still_arriving_but_old_are_stale(w):
    # Luồng đứng ở phía sàn: tin vẫn tới nhưng giờ sự kiện không tiến.
    w.now += 11 * SEC
    w.live.handle("btcusdt@depth5@500ms", put(DEPTH, ["E"], to_epoch_ms(w.now - 11 * SEC)))
    assert {b.reason for b in w.gate.blocks()} == {R.PRICE_STALE} and w.allowed() == []


def test_price_never_received(w):
    w.gate._live = LivePrices((BTC, ETH), clock=lambda: w.now)
    assert {(b.reason, b.symbol) for b in w.gate.blocks()} == {(R.PRICE_STALE, BTC),
                                                               (R.PRICE_STALE, ETH)}


@pytest.mark.parametrize("tf", list(Timeframe))
@pytest.mark.parametrize("state", ["none", "late", "gap"])
def test_any_bad_candle_series_blocks_that_pair(w, tf, state):
    last = expected_open(w.now, tf)
    w.bad_series = {(ETH, tf): {"none": SeriesState(), "gap": SeriesState(last, missing=1),
                                "late": SeriesState(last - 24 * H)}[state]}
    assert w.at(w.now) == {(R.CANDLES_BAD, ETH, None)} and w.allowed() == [BTC]


def test_candle_two_minutes_after_close(w):
    w.now = AT.replace(minute=0) - 10 * H
    w.refresh()
    w.now += H + 2 * MIN - SEC  # nến 1 giờ vừa đóng chưa về
    w.feed.run_due(S.BINANCE_STATUS)
    w.feed.run_due(S.FED_NEWS)
    w.volatility.run_due()
    w.tick()
    assert w.gate.blocks() == []
    w.now += SEC
    w.tick()
    assert {(b.reason, b.symbol) for b in w.gate.blocks()} == {(R.CANDLES_BAD, BTC),
                                                               (R.CANDLES_BAD, ETH)}


# --- FAST-04, FAST-05: biến động mạnh, funding ---------------------------------------------------

@pytest.mark.parametrize("symbol,below,at", [(BTC, "101.49", "101.5"), (ETH, "101.99", "102")])
def test_strong_move_blocks_only_that_pair_at_the_threshold(w, symbol, below, at):
    w.swing = {symbol: (below, 0)}
    assert w.at(w.now) == set()
    w.swing = {symbol: (at, 0)}
    assert w.at(w.now) == {(R.VOLATILITY, symbol, None)}
    assert [b.until for b in w.gate.blocks()] == [None]  # vẫn đang mạnh: chưa biết hết lúc nào
    assert w.allowed() == [s for s in (BTC, ETH) if s != symbol]


def test_strong_move_seen_later_says_until_when(w):
    # Nến cao cách 3 nến: cửa sổ 15 phút cuối còn chứa nó đóng cách đây 1 nến (đúng 5 phút).
    w.swing = {BTC: ("105", 3)}
    w.at(AT - 10 * H)
    assert [(b.reason, b.until) for b in w.gate.blocks()] == [(R.VOLATILITY, w.now + 30 * MIN)]


def test_five_minute_bars_unreadable_is_unknown_not_calm(w, monkeypatch):
    def down(*a, **k):
        raise GatewayError("TIMEOUT")
    monkeypatch.setattr(w, "klines", down)
    w.now += MIN
    w.volatility.run_due()
    w.tick()
    assert w.gate.blocks() == []
    w.now += SEC
    w.tick()
    assert [(b.reason, b.symbol) for b in w.gate.blocks()] == [(R.VOLATILITY_UNKNOWN, BTC),
                                                               (R.VOLATILITY_UNKNOWN, ETH)]


@pytest.mark.parametrize("rate,blocked", [
    ("0.00029999", False), ("0.0003", True), ("-0.00029999", False), ("-0.0003", True),
    ("0", False)])
def test_funding_threshold_both_signs_one_pair(w, rate, blocked):
    w.funding[ETH] = rate
    assert w.at(w.now + SEC) == ({(R.FUNDING_HIGH, ETH, None)} if blocked else set())
    assert w.allowed() == ([BTC] if blocked else [BTC, ETH])


# --- FAST-03: chênh lệch mua / bán giãn ----------------------------------------------------------

def test_wide_spread_blocks_only_that_pair_then_says_until_when(w):
    w.asks = {ETH: "45799.98"}  # 4,58 / 45797,69 × 10.000 = 1,00005 phần vạn
    assert w.at(w.now + MIN) == {(R.SPREAD_WIDE, ETH, None)} and w.allowed() == [BTC]
    assert [b.until for b in w.gate.blocks()] == [None]
    wide = w.now
    w.asks = {ETH: "45799.97"}  # 4,57 → 0,99787: dưới ngưỡng
    for i in range(1, 6):
        w.now = wide + 10 * i * SEC
        w.tick()
        assert [(b.reason, b.symbol, b.until) for b in w.gate.blocks()] \
            == [(R.SPREAD_WIDE, ETH, wide + MIN)]
    w.now = wide + MIN
    w.tick()
    assert w.gate.blocks() == [] and w.allowed() == [BTC, ETH]


def test_wide_spread_stays_blocked_when_the_price_dies(w):
    w.asks = {BTC: "45900"}
    w.at(w.now + MIN)
    w.silent = {(BTC, "dept")}
    w.now += 11 * SEC
    w.tick()
    assert {(b.reason, b.symbol) for b in w.gate.blocks()} == {(R.PRICE_STALE, BTC),
                                                               (R.SPREAD_WIDE, BTC)}


# --- FAST-06: thông cáo chính sách của Fed ngoài lịch --------------------------------------------

PRESS = f"{SITE}newsevents/pressreleases/monetary20261223a.htm"
POST = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


def fed(w, at=POST, url=PRESS, key="a", seen=None):
    w.news.write(S.FED_NEWS, [NewsItem(key, "Federal Reserve issues FOMC statement", "", url, at)],
                 seen or at or w.now)


def test_unscheduled_release_blocks_everything_for_60_minutes_from_posting(w):
    fed(w, seen=POST + 9 * MIN)
    assert w.at(POST + 8 * MIN) == set()  # hệ thống chưa thấy: không nhìn trước
    assert w.at(POST + 9 * MIN) == {(R.FED_UNSCHEDULED, None, None)} and w.allowed() == []
    assert [b.until for b in w.gate.blocks()] == [POST + 60 * MIN]
    assert w.at(POST + 60 * MIN - SEC) == {(R.FED_UNSCHEDULED, None, None)}
    assert w.at(POST + 60 * MIN) == set() and w.allowed() == [BTC, ETH]


@pytest.mark.parametrize("event", [E.FOMC_STATEMENT, E.FOMC_MINUTES])
@pytest.mark.parametrize("off,matched", [(0, True), (5, True), (-5, True), (6, False), (-6, False)])
def test_release_on_the_calendar_is_not_unscheduled(w, event, off, matched):
    w.calendar.sync(S.FED_CALENDAR, [CalendarEntry("f", event, POST + off * MIN)], w.now)
    fed(w)
    assert w.at(POST + 30 * MIN) == (set() if matched else {(R.FED_UNSCHEDULED, None, None)})


def test_only_a_live_timed_fed_event_can_match(w):
    # CPI cùng giờ, sự kiện Fed đã bị gỡ, sự kiện chưa rõ giờ: không cái nào là lịch của bài này.
    w.calendar.sync(S.BLS_CALENDAR, [CalendarEntry("c", E.CPI, POST)], w.now)
    w.calendar.sync(S.FED_CALENDAR, [CalendarEntry("f", E.FOMC_STATEMENT, POST),
                                     CalendarEntry("g", E.FOMC_STATEMENT, POST + 99 * H)], w.now)
    w.now += SEC
    w.calendar.sync(S.FED_CALENDAR, [CalendarEntry("g", E.FOMC_STATEMENT, POST + 99 * H)], w.now)
    fed(w)
    assert w.at(POST + 30 * MIN) == {(R.FED_UNSCHEDULED, None, None)}
    midnight = datetime(2026, 12, 24, 5, tzinfo=UTC)
    w.calendar.sync(S.FED_CALENDAR, [CalendarEntry("h", E.FOMC_STATEMENT, midnight, True),
                                     CalendarEntry("g", E.FOMC_STATEMENT, POST + 99 * H)], w.now)
    fed(w, at=midnight, key="b")
    assert w.at(midnight + MIN) == {(R.FED_UNSCHEDULED, None, None),
                                    (R.CALENDAR_WHOLE_DAY, None, E.FOMC_STATEMENT)}


def test_two_releases_hold_until_the_later_one(w):
    fed(w)
    fed(w, at=POST + 20 * MIN, key="b")
    w.at(POST + 21 * MIN)
    assert [b.until for b in w.gate.blocks()] == [POST + 80 * MIN]


def test_release_without_a_time_counts_from_when_we_saw_it(w):
    w.calendar.sync(S.FED_CALENDAR, [CalendarEntry("f", E.FOMC_MINUTES, POST)], w.now)
    fed(w, at=None, seen=POST)
    assert w.at(POST + 59 * MIN) == {(R.FED_UNSCHEDULED, None, None)}
    assert w.at(POST + 60 * MIN) == set()


def test_speeches_do_not_block_but_unknown_addresses_do(w):
    fed(w, url=f"{SITE}newsevents/speech/bowman20261223a.htm")
    fed(w, url=f"{SITE}newsevents/testimony/bowman20261223a.htm", key="b")
    assert w.at(POST + MIN) == set()
    assert is_policy(PRESS) and is_policy(None) and is_policy(f"{SITE}monetarypolicy/x.htm")


def test_fed_news_unreadable_for_an_hour_is_unknown_and_known_release_still_blocks(w):
    w.at(POST)
    w.dead = {S.FED_NEWS}
    assert w.at(POST + H) == set()
    fed(w, at=POST + 50 * MIN)
    assert w.at(POST + H + SEC) == {(R.FED_NEWS_UNKNOWN, None, None),
                                    (R.FED_UNSCHEDULED, None, None)}
    assert w.allowed() == []
    w.dead = set()
    assert w.at(POST + 2 * H) == set()


def test_nothing_wired_blocks_everything(w):
    g = EntryGate(w, w.calendar, w.news, None, None, None, None, None, (BTC, ETH),
                  clock=lambda: w.now)
    assert {b.reason for b in g.blocks()} == {R.CALENDAR_UNKNOWN, R.MAINTENANCE_UNKNOWN,
                                              R.PAIR_UNUSABLE, R.PRICE_STALE, R.CANDLES_BAD,
                                              R.VOLATILITY_UNKNOWN, R.FED_NEWS_UNKNOWN}
    assert {b.event for b in g.blocks() if b.event} == set(E)
    assert not g.allows_new_orders(BTC)


def test_read_error_blocks_instead_of_raising(w, monkeypatch, caplog):
    def boom(**_):
        raise RuntimeError("postgresql://user:SECRET@db")
    monkeypatch.setattr(w.calendar, "read", boom)
    assert [b.reason for b in w.gate.blocks()] == [R.GATE_ERROR]
    assert w.allowed() == [] and "SECRET" not in str([vars(r) for r in caplog.records])


@pytest.mark.parametrize("took,blocked", [(5 * SEC, False), (6 * SEC, True), (-SEC, True)])
def test_slow_answer_is_not_trusted(w, monkeypatch, took, blocked):
    # DB treo rồi mới trả lời: kết quả tính theo giờ lúc bắt đầu, không dùng được nữa.
    real = w.calendar.read

    def slow(**kw):
        out = real(**kw)
        w.now += took
        return out
    monkeypatch.setattr(w.calendar, "read", slow)
    assert [b.reason for b in w.gate.blocks()] == ([R.GATE_ERROR] if blocked else [])


def test_status_source_healthy_but_nothing_recorded_is_unknown(w):
    feed = OfficialFeed([Job(S.BINANCE_STATUS, lambda now: 0)], clock=lambda: w.now)
    feed.run_due(S.BINANCE_STATUS)
    assert maintenance_state(feed, w.news, w.now - 99 * H) == (None, None)


# --- API -----------------------------------------------------------------------------------------

def test_api_status_explains_why(w):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(w.repo, cfg, binance_env=BinanceEnv.TESTNET, official=w.feed,
                     rules_feed=w.rules, clock=lambda: w.now, disk_paths=(),
                     live_feed=SimpleNamespace(prices=w.live), candle_feed=w.candles,
                     volatility=w.volatility)

    def status():
        c = TestClient(app, base_url=URL, headers={"Origin": URL})
        c.post("/api/auth/login", json={"password": PASSWORD})
        return c, c.get("/api/status").json()
    c, s = status()
    assert (s["safety"], s["allows_new_orders"], s["entry_blocks"]) == ("PAUSED", False, [])
    c.post("/api/safety", json={"action": "RESUME"})
    s = status()[1]
    assert s["allows_new_orders"] is True and s["allowed_symbols"] == [BTC, ETH]
    w.info[MAIN] = change(INFO[MAIN], lambda x: x.update(deliveryDate=1798620600000))
    w.at(w.now + H)
    s = status()[1]
    assert s["allows_new_orders"] is True and s["allowed_symbols"] == [ETH]
    w.calendar.sync(S.BLS_CALENDAR, [CalendarEntry("CPI:x", E.CPI, AT)], w.now)
    w.at(AT)
    s = status()[1]
    assert s["safety"] == "ACTIVE" and s["allows_new_orders"] is False and not s["allowed_symbols"]
    assert {"reason": "CALENDAR_HIGH", "symbol": None, "event": "CPI",
            "until": "2026-12-23T13:45:00Z"} in s["entry_blocks"]
