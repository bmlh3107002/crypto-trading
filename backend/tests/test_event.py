"""GĐ3 — EVT-01 (case 3-C19 … 3-C23): tin sắp ra, vừa ra, mức quan trọng, nguồn chết."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from crypto_trading.analysts.event import (
    AHEAD,
    RECENT,
    TRIGGER,
    VERSION,
    analyze,
    event_handler,
)
from crypto_trading.common.enums import EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.ingestion.official_feed import (
    CALENDAR_STALE,
    Job,
    OfficialFeed,
    calendar_jobs,
)
from crypto_trading.ingestion.sources import bea, fed_fomc
from crypto_trading.ingestion.sources.base import Fetcher, SourceError, SourceInvalid
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import JobRunner, JobState
from crypto_trading.orchestrator.replay import replay
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.safety.entry_gate import calendar_block
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.official import CalendarRow, CalendarStore, CheckStore, LastChecks
from tests.test_calendar import DATES, ICS, entry, fed_get
from tests.test_candles import S as BTC_H1
from tests.test_candles import row as candle_row

E, S, ST = EconomicEvent, OfficialSource, SourceStatus
SEC, MIN, H, D = (timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1),
                  timedelta(days=1))
#: Nến H1 đóng 12:00 UTC ngày 22/12/2026, job chạy sau 27 giây. PCE + GDP lần 3 ra 25,5 giờ sau.
T = datetime(2026, 12, 22, 12, tzinfo=UTC)
NOW = T + 27 * SEC
PCE_AT = datetime(2026, 12, 23, 13, 30, tzinfo=UTC)
OF = {E.FOMC_STATEMENT: S.FED_CALENDAR, E.FOMC_PRESS_CONFERENCE: S.FED_CALENDAR,
      E.FOMC_MINUTES: S.FED_CALENDAR, E.PCE: S.BEA_CALENDAR, E.GDP: S.BEA_CALENDAR,
      E.CPI: S.BLS_CALENDAR, E.NFP: S.BLS_CALENDAR}


def ev(event, at, *, all_day=False, removed=False, key=None, revision=0, **detail) -> CalendarRow:
    return CalendarRow(OF[event], key or f"{event}:{at:%Y-%m-%d}", revision, event, at, all_day,
                       removed, detail, NOW - D)


#: Mỗi nguồn có một sự kiện ở xa: lịch kéo dài quá khoảng đang xét.
FAR = [ev(e, NOW + 60 * D, key="xa") for e in (E.FOMC_STATEMENT, E.PCE, E.CPI)]


def checks(**over) -> dict:
    out = {s: LastChecks(NOW - H, False) for s in (S.FED_CALENDAR, S.BEA_CALENDAR, S.BLS_CALENDAR)}
    return out | {S(k): v for k, v in over.items()}


def run(rows=(), *, now=NOW, far=FAR, **over) -> AnalystOutput:
    return analyze([*rows, *far], checks(**over), now=now)


def names(o: AnalystOutput) -> list[str]:
    return [e["event"] for e in o.features["events"]]


# --- nội dung ------------------------------------------------------------------------------------

def test_hand_checked_day_before_pce_and_gdp():
    o = run([ev(E.PCE, PCE_AT, period="2026-11"),
             ev(E.GDP, PCE_AT, period="2026Q3", estimate="THIRD")])
    assert (o.version, o.symbol, o.timeframe, o.status, o.data_quality) == (
        VERSION, None, None, ST.HEALTHY, 1)
    assert o.as_of == o.computed_at == NOW and o.expires_at == T + H + 2 * MIN
    gdp, pce = o.features["events"]
    assert gdp == {
        "source": "BEA_CALENDAR", "key": "GDP:2026-12-23", "event": "GDP", "period": "2026Q3",
        "estimate": "THIRD", "importance": "MEDIUM", "event_at": "2026-12-23T13:30:00+00:00",
        "time_known": True, "block_from": "2026-12-23T13:25:00+00:00",
        "block_until": "2026-12-23T13:40:00+00:00"}
    assert (pce["event"], pce["importance"], pce["block_from"], pce["block_until"]) == (
        "PCE", "HIGH", "2026-12-23T13:15:00+00:00", "2026-12-23T13:45:00+00:00")
    assert (o.drivers, o.risk_flags, o.quality_flags) == (("EVENTS_AHEAD",), (), ())
    assert o.features["calendar_until"] == (NOW + 60 * D).isoformat()
    assert o.input["rows"] == [["BEA_CALENDAR", "GDP:2026-12-23", 0],
                               ["BEA_CALENDAR", "PCE:2026-12-23", 0]]


def test_no_news_is_said_only_when_every_calendar_is_known():
    o = run()
    assert (o.status, o.features["events"], o.drivers) == (ST.HEALTHY, [], ("NO_EVENTS_AHEAD",))


@pytest.mark.parametrize("off,shown", [
    (-RECENT - SEC, False), (-RECENT, True), (timedelta(0), True), (AHEAD, True),
    (AHEAD + SEC, False)])
def test_edges_of_the_period_shown(off, shown):
    assert names(run([ev(E.CPI, NOW + off)])) == (["CPI"] if shown else [])


def test_period_shown_is_seven_days_ahead_and_one_day_back():
    assert (AHEAD, RECENT) == (7 * D, 24 * H)


def test_calendar_known_until_the_earliest_source_ends():
    far = [replace(f, event_at=NOW + d * D) for f, d in zip(FAR, (90, 30, 60), strict=True)]
    assert run(far=far).features["calendar_until"] == (NOW + 30 * D).isoformat()


def test_sorted_by_time_and_removed_events_left_out():
    o = run([ev(E.NFP, NOW + 3 * D), ev(E.CPI, NOW + D), ev(E.PCE, NOW + 2 * D, removed=True),
             ev(E.FOMC_MINUTES, NOW - H)])
    assert names(o) == ["FOMC_MINUTES", "CPI", "NFP"]


def test_only_past_events_left_is_not_events_ahead():
    assert run([ev(E.CPI, NOW - H)]).drivers == ("NO_EVENTS_AHEAD",)
    # Đã ra nhưng còn trong khoảng chặn: chưa phải "hết chuyện".
    assert run([ev(E.CPI, NOW - 14 * MIN)]).drivers == ("EVENTS_AHEAD",)
    assert run([ev(E.CPI, NOW - 15 * MIN)]).drivers == ("NO_EVENTS_AHEAD",)


# --- chưa rõ giờ ---------------------------------------------------------------------------------

MIDNIGHT = datetime(2026, 12, 23, 5, tzinfo=UTC)  # 0:00 giờ New York


def test_time_unknown_covers_the_whole_day_and_lowers_quality():
    o = run([ev(E.FOMC_STATEMENT, MIDNIGHT, all_day=True, flags=["TIME_NOT_POSTED"])])
    (e,) = o.features["events"]
    assert (e["time_known"], e["importance"], e["block_from"], e["block_until"]) == (
        False, "HIGH", "2026-12-23T05:00:00+00:00", "2026-12-24T05:00:00+00:00")
    assert (o.data_quality, o.quality_flags) == (0.5, ("EVENT_TIME_UNKNOWN",))


@pytest.mark.parametrize("now,shown,unclear", [
    (MIDNIGHT + 24 * H - SEC, True, True),  # chưa hết ngày: có thể vẫn chưa ra
    (MIDNIGHT + 24 * H, True, False), (MIDNIGHT + 48 * H, True, False),
    (MIDNIGHT + 48 * H + SEC, False, False)])
def test_time_unknown_is_recent_only_after_the_day_ends(now, shown, unclear):
    o = run([ev(E.FOMC_STATEMENT, MIDNIGHT, all_day=True)], now=now,
            **{s.value: LastChecks(now, False) for s in checks()})
    assert (bool(names(o)), bool(o.quality_flags)) == (shown, unclear)


def test_press_conference_counts_for_an_hour():
    """Số cụ thể: đổi khoảng chặn là đổi kết quả, phải tăng ``VERSION``."""
    assert VERSION == "event-2"
    (e,) = run([ev(E.FOMC_PRESS_CONFERENCE, PCE_AT)]).features["events"]
    assert (e["importance"], e["block_from"], e["block_until"]) == (
        "HIGH", "2026-12-23T13:15:00+00:00", "2026-12-23T14:30:00+00:00")
    assert run([ev(E.FOMC_PRESS_CONFERENCE, NOW - 59 * MIN)]).drivers == ("EVENTS_AHEAD",)
    assert run([ev(E.FOMC_PRESS_CONFERENCE, NOW - H)]).drivers == ("NO_EVENTS_AHEAD",)


# --- khớp cổng chặn ------------------------------------------------------------------------------

@pytest.mark.parametrize("r", [
    ev(E.CPI, PCE_AT), ev(E.GDP, PCE_AT, estimate="SECOND"), ev(E.GDP, PCE_AT, estimate="LẠ"),
    ev(E.FOMC_MINUTES, PCE_AT), ev(E.FOMC_PRESS_CONFERENCE, PCE_AT),
    ev(E.FOMC_STATEMENT, MIDNIGHT, all_day=True),
    ev(E.FOMC_STATEMENT, datetime(2026, 11, 1, 4, tzinfo=UTC), all_day=True)])  # ngày 25 giờ
def test_windows_are_exactly_the_gates(r):
    """Quét từng phút: khoảng chặn ghi ra trùng với lúc cổng thật sự chặn."""
    now = r.event_at - D
    far = [replace(f, event_at=now + 60 * D) for f in FAR]
    (e,) = run([r], now=now, far=far,
               **{s.value: LastChecks(now, False) for s in checks()}).features["events"]
    start, end = (datetime.fromisoformat(e[k]) for k in ("block_from", "block_until"))
    for m in range(-60, 27 * 60):
        at = r.event_at + m * MIN
        assert (start <= at < end) == (calendar_block(r, at) is not None), at


@pytest.mark.parametrize("off,flagged", [
    # Kết quả hết hạn 13:02; tin mạnh chặn từ 15 phút trước tới 15 phút sau.
    (T + 77 * MIN, False), (T + 77 * MIN - SEC, True), (NOW - 15 * MIN + SEC, True),
    (NOW - 15 * MIN, False)])
def test_event_window_flag_covers_the_life_of_the_result(off, flagged):
    assert run([ev(E.CPI, off)]).risk_flags == (("EVENT_WINDOW",) if flagged else ())


# --- nguồn chết ----------------------------------------------------------------------------------

@pytest.mark.parametrize("last,status", [
    (None, ST.MISSING), (LastChecks(None, False), ST.MISSING),
    (LastChecks(NOW - CALENDAR_STALE - SEC, False), ST.STALE),
    (LastChecks(NOW + SEC, False), ST.STALE),  # giờ máy lùi
    (LastChecks(NOW - H, True), ST.INVALID)])
def test_one_dead_source_means_no_result_at_all(last, status):
    known = checks()
    if last is None:
        del known[S.BEA_CALENDAR]
    else:
        known[S.BEA_CALENDAR] = last
    o = analyze([ev(E.CPI, NOW + H), *FAR], known, now=NOW)
    assert (o.status, o.features, o.data_quality) == (status, {}, 0)
    assert o.drivers == ("BEA_CALENDAR_UNKNOWN",) and not o.usable_at(NOW)


def test_limit_of_a_live_source_and_worst_status_wins():
    assert run(BEA_CALENDAR=LastChecks(NOW - CALENDAR_STALE, False)).status is ST.HEALTHY
    o = run(BEA_CALENDAR=LastChecks(NOW - 9 * D, False), FED_CALENDAR=LastChecks(None, False),
            BLS_CALENDAR=LastChecks(NOW, True))
    assert o.status is ST.INVALID
    assert o.drivers == ("FED_CALENDAR_UNKNOWN", "BEA_CALENDAR_UNKNOWN", "BLS_CALENDAR_UNKNOWN")
    assert run(BEA_CALENDAR=LastChecks(NOW - 9 * D, False),
               FED_CALENDAR=LastChecks(None, False)).status is ST.MISSING


@pytest.mark.parametrize("bea_rows,ok", [
    ([], False), ([ev(E.PCE, NOW + AHEAD - SEC)], False), ([ev(E.PCE, NOW + AHEAD)], True),
    ([ev(E.PCE, NOW + 60 * D, removed=True)], False)])
def test_calendar_that_ends_too_early_is_unknown_not_quiet(bea_rows, ok):
    o = run(bea_rows, far=[FAR[0], FAR[2]])
    assert (o.status is ST.HEALTHY) == ok
    if not ok:
        assert (o.status, o.drivers) == (ST.MISSING, ("BEA_CALENDAR_SHORT",))


# --- các lần tải ---------------------------------------------------------------------------------

def test_checks_point_in_time(pg_repo):
    c = CheckStore(pg_repo)
    assert c.last(as_of=NOW) == {}
    c.write(S.FED_CALENDAR, NOW, "TIMEOUT", False)
    assert c.last(as_of=NOW) == {S.FED_CALENDAR: LastChecks(None, False)}
    c.write(S.FED_CALENDAR, NOW + H, None, False)
    c.write(S.FED_CALENDAR, NOW + 2 * H, "FED_BAD_TIME", True)
    c.write(S.FED_CALENDAR, NOW + 3 * H, "TIMEOUT", False)  # lỗi mạng sau đó: vẫn là trang hỏng
    c.write(S.FED_CALENDAR, NOW + 4 * H, None, False)
    c.write(S.BEA_CALENDAR, NOW + 4 * H, "X" * 99, False)
    got = [c.last(as_of=NOW + i * H).get(S.FED_CALENDAR) for i in range(5)]
    ok = NOW + H
    assert got == [LastChecks(None, False), LastChecks(ok, False), LastChecks(ok, True),
                   LastChecks(ok, True), LastChecks(NOW + 4 * H, False)]
    assert c.last(as_of=NOW - SEC) == {}
    assert c.last(as_of=NOW + 4 * H)[S.BEA_CALENDAR] == LastChecks(None, False)


class Feed:
    def __init__(self, repo, source=S.FED_CALENDAR):
        self.now, self.result, self.source = NOW, 0, source
        self.checks = CheckStore(repo)
        self.feed = OfficialFeed([Job(source, self._run)], clock=lambda: self.now,
                                 checks=self.checks)

    def _run(self, now):
        self.now += 20 * SEC  # tải mất 20 giây
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def go(self, result, after=6 * H):
        self.now, self.result = self.now + after, result
        self.feed.run_due(self.source)
        return self.checks.last(as_of=self.now).get(self.source)


def test_every_load_is_recorded_when_it_finishes(pg_repo):
    f = Feed(pg_repo)
    ok = f.go(0)
    assert ok == LastChecks(f.now, False)
    assert f.go(SourceError("TIMEOUT")) == ok
    assert f.go(SourceInvalid("FED_BAD_TIME")) == replace(ok, invalid=True)
    assert f.go(ValueError("bí mật")) == replace(ok, invalid=True)
    with pg_repo.engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT error, invalid FROM source_checks ORDER BY seq").all()
    assert [tuple(r) for r in rows] == [(None, False), ("TIMEOUT", False), ("FED_BAD_TIME", True),
                                        ("ValueError", False)]
    assert f.go(0) == LastChecks(f.now, False)


def test_exchange_status_is_not_recorded(pg_repo, caplog):
    f = Feed(pg_repo, S.BINANCE_STATUS)
    assert f.go(0) is None and "không ghi được" not in caplog.text


def test_failure_to_record_never_breaks_the_gates_source(pg_repo, monkeypatch, caplog):
    f = Feed(pg_repo)
    monkeypatch.setattr(f.checks, "write", lambda *a: 1 / 0)
    f.go(0)
    assert f.feed.views()[0].status is ST.HEALTHY
    assert "không ghi được lần tải nguồn" in caplog.text


def test_calendar_is_known_only_after_the_download_ends(pg_repo):
    """Job chạy lúc đang tải dở không thấy lịch mới; ``ct-replay`` về sau cũng phải thấy thế."""
    now = [NOW]

    def page(req):
        now[0] += 10 * SEC
        url = str(req.url)
        return httpx.Response(200, text={bea.ICS_URL: ICS, bea.DATES_URL: DATES}.get(url)
                              or fed_get()(url))
    store = CalendarStore(pg_repo)
    fetcher = Fetcher(frozenset({fed_fomc.HOST}) | bea.HOSTS, httpx.MockTransport(page))
    feed = OfficialFeed(calendar_jobs(store, fetcher, lambda: now[0]), clock=lambda: now[0],
                        checks=CheckStore(pg_repo))
    for s in (S.FED_CALENDAR, S.BEA_CALENDAR, S.BLS_CALENDAR):
        began = now[0]
        assert feed.run_due(s)
        rows = [r for r in store.read(as_of=now[0], start=NOW - D, end=NOW + 800 * D)
                if r.source is s]
        assert rows and {r.available_at for r in rows} == {now[0]}
        assert s is S.BLS_CALENDAR or began < now[0]
        assert feed._checks.last(as_of=now[0])[s] == LastChecks(now[0], False)


# --- job -----------------------------------------------------------------------------------------

def load(repo, at=NOW - H, *, extra=(), sources=(S.FED_CALENDAR, S.BEA_CALENDAR, S.BLS_CALENDAR)):
    far = {S.FED_CALENDAR: E.FOMC_STATEMENT, S.BEA_CALENDAR: E.PCE, S.BLS_CALENDAR: E.CPI}
    for s in sources:
        mine = [e for e in extra if OF[e.event] is s]
        CalendarStore(repo).sync(s, [entry("xa", NOW + 60 * D, far[s]), *mine], at)
        CheckStore(repo).write(s, at, None, False)


def close_candle(repo, hour):
    CandleStore(repo).ingest(BTC_H1, [candle_row(hour - H)], server_time=hour,
                             ingested_at=hour + 20 * SEC, backfill=False)


def tick(repo, now):
    events, jobs = EventLogStore(repo), JobLogStore(repo)
    runner = JobRunner(jobs, events, (event_handler(CalendarStore(repo), CheckStore(repo)),),
                       clock=lambda: now)
    EventScanner(events, runner, clock=lambda: now).run_once()
    return runner.run_once()


def last(repo) -> AnalystOutput:
    return AnalystOutput.model_validate(JobLogStore(repo).last_result("EVENT", VERSION, None))


def test_runs_once_per_btc_h1_candle_and_replays_identically(pg_repo):
    load(pg_repo, extra=[entry("PCE:2026-11", PCE_AT, E.PCE, period="2026-11")])
    assert tick(pg_repo, NOW - MIN) == 0  # lịch đổi không tự kích hoạt
    close_candle(pg_repo, T)
    assert (tick(pg_repo, NOW), tick(pg_repo, NOW + 10 * SEC)) == (1, 0)
    o = last(pg_repo)
    assert (names(o), o.computed_at) == (["PCE"], NOW) and o.usable_at(NOW)
    # Về sau lịch dời, nguồn hỏng: kết quả cũ tính lại vẫn y nguyên.
    load(pg_repo, NOW + 2 * MIN, extra=[entry("PCE:2026-11", PCE_AT + D, E.PCE, period="2026-11")])
    CheckStore(pg_repo).write(S.FED_CALENDAR, NOW + 3 * MIN, "FED_BAD_TIME", True)
    assert tick(pg_repo, NOW + 4 * MIN) == 0
    rep = replay(pg_repo, (event_handler(CalendarStore(pg_repo), CheckStore(pg_repo)),),
                 now=NOW + H)
    assert (rep.jobs, rep.problems) == (1, [])
    close_candle(pg_repo, T + H)
    tick(pg_repo, NOW + H)
    assert (last(pg_repo).status, last(pg_repo).drivers) == (ST.INVALID, ("FED_CALENDAR_UNKNOWN",))


def test_moved_event_shows_its_new_time(pg_repo):
    load(pg_repo, extra=[entry("PCE:2026-11", PCE_AT, E.PCE)])
    load(pg_repo, NOW - MIN, extra=[entry("PCE:2026-11", PCE_AT + D, E.PCE)])
    close_candle(pg_repo, T)
    tick(pg_repo, NOW)
    o = last(pg_repo)
    assert [e["event_at"] for e in o.features["events"]] == ["2026-12-24T13:30:00+00:00"]
    assert o.input["rows"] == [["BEA_CALENDAR", "PCE:2026-11", 1]]


def test_never_loaded_is_missing(pg_repo):
    load(pg_repo, sources=(S.FED_CALENDAR, S.BLS_CALENDAR))
    close_candle(pg_repo, T)
    tick(pg_repo, NOW)
    assert (last(pg_repo).status, last(pg_repo).drivers) == (ST.MISSING, ("BEA_CALENDAR_UNKNOWN",))


def test_reads_far_enough_back_for_a_25_hour_day(pg_repo):
    # Ngày đổi về giờ mùa đông, chưa rõ giờ: hết ngày 24 giờ sau vẫn phải còn trong danh sách.
    start = datetime(2026, 11, 1, 4, tzinfo=UTC)
    now = start + 25 * H + RECENT
    e = replace(entry("FOMC_STATEMENT:x", start, E.FOMC_STATEMENT), all_day=True)
    load(pg_repo, now - H, extra=[e])
    h = event_handler(CalendarStore(pg_repo), CheckStore(pg_repo))
    assert names(AnalystOutput.model_validate(h.run(None, now))) == ["FOMC_STATEMENT"]
    assert names(AnalystOutput.model_validate(h.run(None, now + SEC))) == []


def test_registered_and_wants_only_its_trigger(pg_repo):
    (h,) = [h for h in build_handlers(pg_repo) if h.job_type == "EVENT"]
    assert (h.version, h.latest_only, TRIGGER) == (VERSION, True, "MAINNET:BTCUSDT:1h")

    class X:
        def __init__(self, kind, subject):
            self.event_type, self.subject = kind, subject
    assert h.wants(X(EventType.CANDLE_CLOSED, TRIGGER))
    assert not h.wants(X(EventType.CANDLE_CLOSED, "MAINNET:ETHUSDT:1h"))
    assert not h.wants(X(EventType.CANDLE_CLOSED, "MAINNET:BTCUSDT:4h"))
    assert not h.wants(X(EventType.CALENDAR_UPDATED, TRIGGER))


def test_finished_job_state(pg_repo):
    load(pg_repo)
    close_candle(pg_repo, T)
    tick(pg_repo, NOW)
    (r,) = JobLogStore(pg_repo).latest([e.event_id for e in EventLogStore(pg_repo).read(
        as_of=NOW) if e.subject == TRIGGER]).values()
    assert (r.job_type, r.state) == ("EVENT", JobState.SUCCEEDED)
