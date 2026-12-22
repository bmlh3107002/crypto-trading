"""ORC-01 (case 2-C19 … 2-C24): nhật ký sự kiện suy ra từ dữ liệu đã lưu."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import IntegrityError

from crypto_trading.common.enums import BinanceEnv, EconomicEvent, Metric, OfficialSource, Timeframe
from crypto_trading.ingestion.candles import Series
from crypto_trading.ingestion.sources.base import CalendarEntry
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.orchestrator.jobs import JobRunner
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage import event_log as module
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.event_log import EventLogStore, derive
from crypto_trading.storage.market_facts import RulesStore
from crypto_trading.storage.metrics import MetricStore
from crypto_trading.storage.official import CalendarStore, CheckStore, NewsStore
from crypto_trading.storage.schema import event_log, market_metrics
from tests.test_candles import row
from tests.test_market_facts import rules

E, S, MAIN = EventType, OfficialSource, BinanceEnv.MAINNET
MIN, H, SEC = timedelta(minutes=1), timedelta(hours=1), timedelta(seconds=1)
T0 = datetime(2026, 12, 22, 5, 0, tzinfo=UTC)
H1 = Series(MAIN, "BTCUSDT", Timeframe.H1)


class Rig:
    def __init__(self, repo):
        self.repo, self.log = repo, EventLogStore(repo)

    def candle(self, open_time, seen, backfill=False, **kw):
        CandleStore(self.repo).ingest(H1, [row(open_time, **kw)], server_time=seen,
                                      ingested_at=seen, backfill=backfill)

    def metric(self, at, seen, value="1", lag=None):
        rows = [(at, {Metric.OPEN_INTEREST: Decimal(value)})]
        MetricStore(self.repo).write(MAIN, "BTCUSDT", rows, ingested_at=seen, backfill_lag=lag)

    def calendar(self, at, seen, key="CPI:x"):
        CalendarStore(self.repo).sync(S.BLS_CALENDAR, [CalendarEntry(key, EconomicEvent.CPI, at)],
                                      seen)

    def news(self, key, seen, at=None, source=S.FED_NEWS, title="t"):
        NewsStore(self.repo).write(source, [NewsItem(key, title, "nội dung", None, at)], seen)

    def everything(self):
        self.candle(T0, T0 + H + 5 * SEC)
        self.metric(T0 + H, T0 + H + 66 * SEC)
        self.calendar(T0 + 99 * H, T0 + MIN)
        self.news("a", T0 + 9 * MIN, at=T0)
        self.news("m", T0 + 2 * MIN, source=S.BINANCE_STATUS, title="MAINTENANCE")
        RulesStore(self.repo).save(MAIN, rules(), T0 + 3 * MIN)


@pytest.fixture
def x(pg_repo):
    return Rig(pg_repo)


def test_every_source_becomes_an_event_in_the_order_we_learned_it(x):
    x.everything()
    got = x.log.scan(T0 + 2 * H)
    assert [(e.event_type, e.subject, e.occurred_at - T0, e.known_at - T0) for e in got] == [
        (E.CALENDAR_UPDATED, "BLS_CALENDAR:CPI:x", MIN, MIN),
        (E.EXCHANGE_STATUS, "BINANCE_STATUS", 2 * MIN, 2 * MIN),
        (E.RULES_CHANGED, "MAINNET:BTCUSDT", 3 * MIN, 3 * MIN),
        (E.NEWS_PUBLISHED, "FED_NEWS:a", 0 * MIN, 9 * MIN),
        (E.CANDLE_CLOSED, "MAINNET:BTCUSDT:1h", H, H + 5 * SEC),
        (E.METRIC_UPDATED, "MAINNET:BTCUSDT:OPEN_INTEREST", H, H + 66 * SEC)]
    assert [e.version for e in got if e.event_type is not E.RULES_CHANGED] == [
        "r0", "m:r0", "r0", "2026-12-22T05:00:00+00:00:r0", "2026-12-22T06:00:00+00:00:r0"]
    by = {e.event_type: e.payload for e in got}
    assert by[E.CANDLE_CLOSED] == {"env": "MAINNET", "symbol": "BTCUSDT", "timeframe": "1h",
                                   "open_time": "2026-12-22T05:00:00+00:00", "revision": 0}
    assert by[E.METRIC_UPDATED] == {"env": "MAINNET", "symbol": "BTCUSDT", "revision": 0,
                                    "metric": "OPEN_INTEREST", "at": "2026-12-22T06:00:00+00:00"}
    assert by[E.CALENDAR_UPDATED] == {
        "source": "BLS_CALENDAR", "key": "CPI:x", "revision": 0, "event": "CPI",
        "event_at": "2026-12-26T08:00:00+00:00", "all_day": False, "removed": False}
    assert by[E.EXCHANGE_STATUS]["state"] == "MAINTENANCE"
    assert by[E.NEWS_PUBLISHED] == {"source": "FED_NEWS", "key": "a", "revision": 0}
    assert set(by[E.RULES_CHANGED]) == {"env", "symbol", "seq"}
    assert x.log.read(as_of=T0 + 2 * H) == got


def test_rescan_and_restart_add_nothing(x):
    x.everything()
    assert len(x.log.scan(T0 + 2 * H)) == 6
    assert x.log.scan(T0 + 2 * H) == [] and x.log.scan(T0 + 3 * H) == []
    assert EventLogStore(x.repo).scan(T0 + 50 * H) == []
    assert len(x.log.read(as_of=T0 + 99 * H)) == 6


def test_revisions_are_new_events(x):
    x.candle(T0, T0 + H + SEC)
    x.metric(T0, T0 + MIN)
    x.log.scan(T0 + 2 * H)
    x.candle(T0, T0 + 2 * H + SEC, close="100.7")
    x.metric(T0, T0 + 2 * H + 2 * SEC, value="2")
    got = x.log.scan(T0 + 3 * H)
    assert [e.version[-3:] for e in got] == [":r1", ":r1"]
    assert got[0].occurred_at == T0 + H and got[0].known_at == T0 + 2 * H + SEC


def test_first_history_load_is_not_news_but_catch_up_after_downtime_is(x):
    x.candle(T0 - 50 * H, T0, backfill=True)
    x.metric(T0 - 50 * H, T0, lag=H)
    assert x.log.scan(T0) == []
    x.candle(T0 - 3 * H, T0 + 9 * H)  # backend tắt, nhận muộn 11 giờ
    [e] = x.log.scan(T0 + 9 * H)
    assert (e.occurred_at, e.known_at) == (T0 - 2 * H, T0 + 9 * H)


def test_nothing_from_the_future(x):
    x.everything()
    assert [e.event_type for e in x.log.scan(T0 + 3 * MIN)] == [
        E.CALENDAR_UPDATED, E.EXCHANGE_STATUS, E.RULES_CHANGED]
    assert x.log.scan(T0 + 9 * MIN - SEC) == []
    assert [e.event_type for e in x.log.scan(T0 + 9 * MIN)] == [E.NEWS_PUBLISHED]
    assert x.log.read(as_of=T0 + 2 * MIN - SEC)[-1].event_type is E.CALENDAR_UPDATED


def test_fed_news_readable_again_is_an_event_only_when_it_was_unknown(x):
    def check(at, error=None, invalid=False, source=S.FED_NEWS):
        CheckStore(x.repo).write(source, T0 + at, error, invalid)
    for at, *rest in [
            (0 * MIN,),  # lần đầu tiên → sự kiện
            (10 * MIN,), (20 * MIN, "TIMEOUT"), (30 * MIN,),  # lỗi mạng ngắn: vẫn còn dùng được
            (90 * MIN,),  # đúng 1 giờ: vẫn còn dùng được
            (150 * MIN + SEC,),  # quá 1 giờ (máy tắt) → sự kiện
            (160 * MIN, "FEED_NOT_XML", True), (161 * MIN, "TIMEOUT"),
            (170 * MIN,), (180 * MIN,),  # hết trang hỏng → một sự kiện
            (300 * MIN, "TIMEOUT"), (310 * MIN,)]:  # mất mạng lâu → sự kiện
        check(at, *rest)
    check(5 * MIN, source=S.BLS_CALENDAR)
    want = [0 * MIN, 150 * MIN + SEC, 170 * MIN, 310 * MIN]
    hi = T0 + 9 * H
    with x.repo.engine.connect() as conn:
        everything = derive(conn, None, hi)
        assert [e.known_at - T0 for e in everything] == want
        # Quét từ mốc nào cũng ra đúng các sự kiện sau mốc đó.
        for m in range(-10, 320):
            lo = T0 + m * MIN
            assert derive(conn, lo, hi) == [e for e in everything if e.known_at > lo], m
        assert derive(conn, None, T0 + 150 * MIN) == everything[:1]
    e = everything[0]
    assert (e.event_type, e.subject, e.occurred_at) == (E.SOURCE_RECOVERED, "FED_NEWS", T0)
    assert e.payload == {"source": "FED_NEWS", "seq": int(e.version[1:])}


def test_late_commit_within_a_day_is_caught(x):
    x.news("a", T0)
    x.log.scan(T0)
    x.news("cham", T0 - 24 * H + SEC)  # có giờ biết cũ hơn mốc nhưng ghi sau
    assert [e.subject for e in x.log.scan(T0 + MIN)] == ["FED_NEWS:cham"]


def test_clock_that_ran_fast_then_corrected_loses_nothing(x):
    x.news("tuong-lai", T0 + 72 * H)  # giờ máy nhanh 3 ngày
    assert len(x.log.scan(T0 + 72 * H)) == 1
    x.news("dung-gio", T0 + MIN)
    assert [e.subject for e in x.log.scan(T0 + 2 * MIN)] == ["FED_NEWS:dung-gio"]
    assert x.log.scan(T0 + 3 * MIN) == []


def test_old_events_are_not_returned_as_new_after_a_long_gap(x):
    x.news("cu", T0)
    x.news("moi", T0 + 72 * H)
    assert len(x.log.scan(T0 + 72 * H)) == 2
    x.news("moi-hon", T0 + 73 * H)
    assert [e.subject for e in x.log.scan(T0 + 73 * H)] == ["FED_NEWS:moi-hon"]


def test_known_time_is_the_later_of_received_and_available(x):
    # Giờ máy chậm hơn sàn: nhận "trước" lúc nến đóng → biết lúc nến đóng.
    CandleStore(x.repo).ingest(H1, [row(T0)], server_time=T0 + H + SEC,
                               ingested_at=T0 + H - MIN, backfill=False)
    with x.repo.engine.begin() as conn:  # nhận muộn hơn available_at mà không mang cờ nạp bù
        conn.execute(insert(market_metrics).values(
            env="MAINNET", symbol="BTCUSDT", metric="OPEN_INTEREST", at=T0, revision=0, value=1,
            ingested_at=T0 + 2 * H, available_at=T0 + MIN, flags=[]))
    assert [e.known_at - T0 for e in x.log.scan(T0 + 3 * H)] == [H, 2 * H]


def test_each_rules_change_is_its_own_event_and_scan_time_is_kept(x):
    for i, step in enumerate(("0.10", "0.20")):
        changed = rules().model_copy(update={"tick_size": Decimal(step)})
        RulesStore(x.repo).save(MAIN, changed, T0 + i * MIN)
    assert len(x.log.scan(T0 + H)) == 2 == len(x.log.read(as_of=T0 + H))
    with x.repo.engine.connect() as conn:
        assert set(conn.scalars(select(event_log.c.recorded_at))) == {T0 + H}


def test_news_time_ahead_of_us_or_missing(x):
    x.news("a", T0, at=T0 + 4 * MIN)
    x.news("b", T0)
    assert [e.occurred_at for e in x.log.scan(T0)] == [T0, T0]


def test_same_log_whatever_the_scan_rhythm(x, pg_repo):
    """Quét dày, quét thưa hay chạy lại một lần → cùng nhật ký, cùng thứ tự."""
    rng = random.Random(7)
    now, made = T0, 0
    for i in range(60):
        now += timedelta(seconds=rng.randrange(1, 900))
        kind = rng.randrange(3)
        if kind == 0:
            x.news(f"n{i}", now, at=now - MIN)
        elif kind == 1:
            x.metric(T0 - rng.randrange(20) * H, now, value=str(i + 1))
        else:
            x.calendar(T0 + 500 * H + i * MIN, now)
        made += 1
        if rng.random() < 0.4:
            x.log.scan(now)
    x.log.scan(now)
    with pg_repo.engine.connect() as conn:
        again = derive(conn, None, now)
    assert x.log.read(as_of=now) == again and len(again) == made
    assert [e.order_key for e in again] == sorted(e.order_key for e in again)


def test_order_is_by_bytes_not_by_database_language(x):
    for k in ("b", "A", "a", "B", "_"):
        x.news(k, T0)
    got = [e.subject[-1] for e in x.log.scan(T0)]
    assert got == ["A", "B", "_", "a", "b"] == [e.subject[-1] for e in x.log.read(as_of=T0)]


def test_large_first_scan_is_written_in_chunks(x, monkeypatch):
    monkeypatch.setattr(module, "_CHUNK", 3)
    for i in range(8):
        x.news(f"n{i}", T0 + i * SEC)
    assert len(x.log.scan(T0 + MIN)) == 8 == len(x.log.read(as_of=T0 + MIN))


def test_read_window_and_limit(x):
    for i in range(4):
        x.news(f"n{i}", T0 + i * MIN)
    x.log.scan(T0 + H)
    got = x.log.read(as_of=T0 + 2 * MIN, since=T0)
    assert [e.subject for e in got] == ["FED_NEWS:n1", "FED_NEWS:n2"]
    assert len(x.log.read(as_of=T0 + H, limit=3)) == 3


@pytest.mark.parametrize("kw", [
    {"occurred_at": T0 + SEC}, {"subject": ""}, {"subject": "a|b"}, {"subject": "x" * 129},
    {"version": ""}, {"version": "x" * 65}, {"known_at": T0.replace(tzinfo=None)}])
def test_bad_event_is_refused(kw):
    ok = {"subject": "s", "version": "v", "occurred_at": T0, "known_at": T0}
    Event(E.CANDLE_CLOSED, **ok)
    with pytest.raises(ValueError):
        Event(E.CANDLE_CLOSED, **(ok | kw))


def test_id_depends_on_every_part():
    ids = {Event(*a, T0, T0).event_id for a in (
        (E.CANDLE_CLOSED, "a", "b"), (E.NEWS_PUBLISHED, "a", "b"), (E.CANDLE_CLOSED, "x", "b"),
        (E.CANDLE_CLOSED, "a", "x"))}
    assert len(ids) == 4 and {len(i) for i in ids} == {40}


@pytest.mark.parametrize("occurred,known,recorded", [(1, 0, 2), (0, 2, 1)])
def test_db_refuses_impossible_times(pg_repo, occurred, known, recorded):
    with pytest.raises(IntegrityError), pg_repo.engine.begin() as conn:
        conn.execute(insert(event_log).values(
            event_id="x", event_type="X", subject="s", version="v", payload={},
            occurred_at=T0 + occurred * SEC, known_at=T0 + known * SEC,
            recorded_at=T0 + recorded * SEC))


# --- luồng nền -----------------------------------------------------------------------------------

def test_db_error_is_logged_once_and_the_next_tick_catches_up(x, monkeypatch, caplog):
    scanner = EventScanner(x.log, JobRunner(None, None, ()), clock=lambda: T0 + H)
    real = EventLogStore.scan

    def boom(*_):
        raise RuntimeError("postgresql://SECRET")
    monkeypatch.setattr(EventLogStore, "scan", boom)
    x.news("a", T0)
    assert scanner.run_once() == 0 and scanner.run_once() == 0
    monkeypatch.setattr(EventLogStore, "scan", real)
    caplog.set_level("INFO", logger="crypto_trading.events")
    assert scanner.run_once() == 1 and scanner.run_once() == 0
    assert "SECRET" not in str([vars(r) for r in caplog.records])
    ours = [r for r in caplog.records if r.name == "crypto_trading.events"]
    assert [r.getMessage() for r in ours] == ["quét sự kiện", "quét sự kiện", "sự kiện mới"]
    assert [r.levelname for r in ours] == ["ERROR", "INFO", "INFO"]
    assert ours[0].error_type == "RuntimeError" and ours[2].counts == {"NEWS_PUBLISHED": 1}


def test_failure_half_way_writes_nothing(x, monkeypatch):
    monkeypatch.setattr(module, "_CHUNK", 1)
    x.news("a", T0)
    x.news("b", T0)
    with x.repo.engine.begin() as conn:
        conn.execute(text("ALTER TABLE event_log ADD CONSTRAINT t CHECK (subject <> 'FED_NEWS:b')"))
    with pytest.raises(IntegrityError):
        x.log.scan(T0)
    with x.repo.engine.connect() as conn:
        assert conn.execute(select(event_log)).all() == []
