"""ING-10, ING-12 (case 1-C20 … 1-C23): lịch kinh tế Mỹ. Trang mẫu cắt từ trang thật 2026-12-22."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion import official_feed as of
from crypto_trading.ingestion.official_feed import Job, OfficialFeed, unknown_events
from crypto_trading.ingestion.sources import base, bea, bls, fed_fomc
from crypto_trading.ingestion.sources.base import (
    CalendarEntry,
    Fetcher,
    SourceError,
    SourceInvalid,
)
from crypto_trading.storage.official import CalendarStore
from tests.test_auth import HASH, PASSWORD, URL

NOW = datetime(2026, 12, 22, 4, 30, tzinfo=UTC)
H, D = timedelta(hours=1), timedelta(days=1)
E, S = EconomicEvent, OfficialSource
OK, STALE, MISSING, INVALID = (SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING,
                               SourceStatus.INVALID)
DATA = Path(__file__).parent / "data" / "official"
MEETINGS, DEC, JAN, ICS, DATES = ((DATA / n).read_text() for n in (
    "fed_meetings.htm", "fed_2026_december.htm", "fed_2027_january.htm", "bea.ics",
    "bea_dates.json"))
INDEX = ('<a href="/newsevents/2026-04.htm">x</a><a href="/newsevents/2026-december.htm">x</a>'
         '<a href="/newsevents/2027-january.htm">x</a>')


def utc(*a: int) -> datetime:
    return datetime(*a, tzinfo=UTC)


CPI_AT = utc(2027, 1, 13, 13, 30)


def entry(key: str = "CPI:2026-12", at: datetime = CPI_AT,
          event: E = E.CPI, **kw) -> CalendarEntry:
    return CalendarEntry(key, event, at, kw.pop("all_day", False), kw)


def fed_get(**over: str):
    pages = {fed_fomc.MEETINGS_URL: MEETINGS, fed_fomc.INDEX_URL: INDEX,
             f"{fed_fomc.BASE}/newsevents/2026-december.htm": DEC,
             f"{fed_fomc.BASE}/newsevents/2027-january.htm": JAN}
    names = {"meetings": fed_fomc.MEETINGS_URL, "index": fed_fomc.INDEX_URL,
             "dec": f"{fed_fomc.BASE}/newsevents/2026-december.htm",
             "jan": f"{fed_fomc.BASE}/newsevents/2027-january.htm"}
    pages |= {names[k]: v for k, v in over.items()}
    return pages.__getitem__


def by_key(entries: list[CalendarEntry]) -> dict[str, CalendarEntry]:
    return {e.key: e for e in entries}


# --- Fed -----------------------------------------------------------------------------------------

def test_fed_real_pages_hand_checked():
    got = by_key(fed_fomc.collect(fed_get(), utc(2026, 12, 8)))
    s = got["FOMC_STATEMENT:2026-12-09"]  # 2:00 p.m. giờ New York mùa đông = 19:00 UTC
    assert (s.event_at, s.all_day, s.detail["flags"]) == (utc(2026, 12, 9, 19), False, [])
    assert got["FOMC_PRESS_CONFERENCE:2026-12-09"].event_at == utc(2026, 12, 9, 19, 30)
    assert got["FOMC_MINUTES:2026-12-30"].event_at == utc(2026, 12, 30, 19)


def test_fed_time_not_posted_is_whole_day_never_guessed():
    e = by_key(fed_fomc.collect(fed_get(), NOW))["FOMC_STATEMENT:2027-01-27"]
    assert e.all_day and e.event_at == utc(2027, 1, 27, 5)  # 0:00 New York
    assert e.detail["flags"] == ["TIME_NOT_POSTED"] and e.detail["tentative"] is False
    later = by_key(fed_fomc.collect(fed_get(), NOW))["FOMC_STATEMENT:2027-03-17"]
    assert later.detail["tentative"] is True  # cuộc họp tháng 1 chưa diễn ra
    assert later.event_at == utc(2027, 3, 17, 4)  # đã sang giờ mùa hè


@pytest.mark.parametrize("dec", [
    DEC.replace("December&nbsp;8 - 9", "December&nbsp;7 - 8"),  # ngày họp lệch trang lịch họp
    DEC.replace("<p>9</p>", "<p>10</p>")])  # ngày công bố khác ngày cuối họp
def test_fed_sources_disagree(dec):
    got = by_key(fed_fomc.collect(fed_get(dec=dec), utc(2026, 12, 8)))
    s = got["FOMC_STATEMENT:2026-12-09"]
    assert s.all_day and s.detail["flags"] == ["SOURCES_DISAGREE"]


def test_fed_statement_missing_from_meetings_page_is_kept():
    dec = DEC.replace("December&nbsp;8 - 9", "December&nbsp;14 - 15").replace("<p>9</p>",
                                                                              "<p>15</p>")
    e = by_key(fed_fomc.collect(fed_get(dec=dec), utc(2026, 12, 8)))["FOMC_STATEMENT:2026-12-15"]
    assert e.all_day and e.detail["flags"] == ["SOURCES_DISAGREE"]


@pytest.mark.parametrize("over,code", [
    ({"meetings": "<html>Access Denied</html>"}, "FED_NO_MEETING_TABLE"),
    ({"meetings": MEETINGS.replace("8-9*", "8 to 9")}, "FED_BAD_MEETING_ROW"),
    ({"meetings": MEETINGS.replace("<strong>December</strong>", "<b>December</b>")},
     "FED_BAD_MEETING_ROW"),
    ({"meetings": MEETINGS.replace("<strong>December</strong>", "<strong>Dezember</strong>")},
     "FED_BAD_MONTH"),
    ({"meetings": MEETINGS.replace("8-9*", "30-31*").replace("December", "February")},
     "FED_BAD_DATE"),
    ({"index": "<html></html>"}, "FED_NO_MONTH_LINK"),
    ({"index": INDEX.replace("2026-december", "2026-november")}, "FED_NO_MONTH_LINK"),
    ({"dec": JAN}, "FED_MONTH_MISMATCH"), ({"dec": "<html></html>"}, "FED_NO_MONTH_TITLE"),
    ({"dec": DEC.replace("2:30 p.m.", "14:30")}, "FED_BAD_TIME"),
    ({"dec": DEC.replace("FOMC Press Conference", "FOMC Surprise")}, "FED_BAD_FOMC_ROW"),
    ({"dec": DEC.replace("<p>2:30 p.m.</p>", "<b>2:30 p.m.</b>")}, "FED_BAD_FOMC_ROW"),
    ({"dec": DEC.replace("<p>9</p>", "<p>9 (tentative)</p>")}, "FED_BAD_DATE"),
    ({"dec": DEC.replace("Two-day meeting", "Meeting")}, "FED_BAD_FOMC_ROW")])
def test_fed_unknown_format_rejects_everything(over, code):
    with pytest.raises(SourceInvalid, match=f"^{code}$"):
        fed_fomc.collect(fed_get(**over), NOW)


def test_fed_page_stuck_in_the_past():
    only_2026 = MEETINGS[:MEETINGS.index("2027 FOMC Meetings") - 1]
    with pytest.raises(SourceInvalid, match="FED_NO_FUTURE_MEETING"):
        fed_fomc.build(fed_fomc.parse_meetings(only_2026 + "<"), [], NOW)


def test_fed_january_minutes_refer_to_previous_year():
    page = DEC.replace("December 2026", "January 2027").replace(
        "December&nbsp;8 - 9", "January&nbsp;26 - 27")
    month, rel = fed_fomc.parse_month(page)
    ends = {r.event: r.meeting_end for r in rel}
    assert month.isoformat() == "2027-01-01"
    assert ends[E.FOMC_MINUTES].isoformat() == "2026-12-09"


# --- BEA -----------------------------------------------------------------------------------------

def test_bea_real_files_hand_checked():
    got = by_key(bea.collect({bea.ICS_URL: ICS, bea.DATES_URL: DATES}.__getitem__, NOW))
    assert got["GDP:2026Q3:THIRD"].event_at == utc(2026, 12, 23, 13, 30)
    assert got["PCE:2026-11"].event_at == utc(2026, 12, 23, 13, 30)
    assert got["GDP:2026Q4:ADVANCE"].event_at == utc(2027, 1, 28, 13, 30)
    assert not any(e.all_day for k, e in got.items() if "UNMATCHED" not in k)


def test_bea_files_disagree():
    dates = DATES.replace("2026-12-23T13:30:00", "2026-12-24T13:30:00")
    got = by_key(bea.collect({bea.ICS_URL: ICS, bea.DATES_URL: dates}.__getitem__, NOW))
    e = got["PCE:2026-11"]
    assert e.all_day and e.event_at == utc(2026, 12, 23, 5)
    assert e.detail["flags"] == ["SOURCES_DISAGREE"]
    assert got["PCE:UNMATCHED:2026-12-24"].all_day  # ngày kia cũng giữ, không chọn bừa


def ics_with(old: str, new: str) -> str:
    assert old in ICS
    return ICS.replace(old, new)


@pytest.mark.parametrize("ics,dates,code", [
    ("<html>Access Denied</html>", DATES, "BEA_NOT_ICS"),
    (ICS.replace("END:VCALENDAR", ""), DATES, "BEA_NOT_ICS"),  # tải đứt giữa chừng
    (ics_with("DTSTART:20261223T133000Z", "DTSTART:20261223T133000"), DATES,
     "BEA_BAD_TIME"),
    (ics_with("Outlays\\, November 2026", "Outlays for November"), DATES, "BEA_BAD_TITLE"),
    (ics_with("GDP (Advance Estimate)\\, 4th Quarter", "GDP (Flash)\\, 4th Quarter"), DATES,
     "BEA_BAD_TITLE"),
    (ics_with("Outlays\\, November 2026", "Outlays\\, December 2026"), DATES, "BEA_DUPLICATE"),
    (ICS, "{}", "BEA_BAD_DATES"), (ICS, "<html>", "BEA_BAD_DATES"),
    (ICS, DATES.replace("+00:00", ""), "BEA_BAD_DATES")])
def test_bea_unknown_format_rejects_everything(ics, dates, code):
    with pytest.raises(SourceInvalid, match=f"^{code}$"):
        bea.build(bea.parse_ics(ics), bea.parse_dates(dates), NOW)


def test_bea_nothing_in_future():
    with pytest.raises(SourceInvalid, match="BEA_NO_FUTURE_RELEASE"):
        bea.build(bea.parse_ics(ICS), bea.parse_dates(DATES), utc(2030, 1, 1))
    # Lần cuối vừa qua hôm trước: vẫn còn trong danh sách nhưng không phải tương lai.
    past = {e: {utc(2027, 2, 25, 13, 30)} for e in (E.GDP, E.PCE)}
    with pytest.raises(SourceInvalid, match="BEA_NO_FUTURE_RELEASE"):
        bea.build(bea.parse_ics(ICS), past, utc(2027, 2, 26))


def test_bea_cancelled_event_is_dropped():
    ev = "SUMMARY:Personal Income and Outlays\\, November 2026\n"
    got = [e.summary for e in bea.parse_ics(ics_with(ev, ev + "STATUS:CANCELLED\n"))]
    assert "Personal Income and Outlays, November 2026" not in got and len(got) > 5


# --- BLS -----------------------------------------------------------------------------------------

def test_bls_hand_checked_both_sides_of_dst():
    got = by_key(bls.collect(NOW))
    assert got["NFP:2026-12"].event_at == utc(2027, 1, 8, 13, 30)
    assert got["CPI:2026-12"].event_at == utc(2027, 1, 13, 13, 30)
    assert got["CPI:2027-02"].event_at == utc(2027, 3, 10, 13, 30)  # 4 ngày trước đổi giờ
    assert got["CPI:2027-03"].event_at == utc(2027, 4, 13, 12, 30)
    assert "CPI:2026-11" not in got  # đã qua hơn 7 ngày


def test_bls_table_expiring_is_invalid_not_silent():
    last = utc(2027, 12, 3, 13, 30)  # NFP cuối bảng
    assert bls.collect(last - bls.EXPIRY)
    with pytest.raises(SourceInvalid, match="BLS_TABLE_EXPIRING"):
        bls.collect(last - bls.EXPIRY + timedelta(seconds=1))


@pytest.mark.parametrize("rows", [
    (("2026-10", "2026-11-10"), ("2026-12", "2027-01-13")),  # sót một tháng
    (("2026-10", "2026-12-10"),), (("2026-10", "2026-11-14"),)])  # sai tháng; thứ Bảy
def test_bls_table_typos(rows):
    with pytest.raises(SourceInvalid, match="BLS_BAD_TABLE"):
        bls.check_table({E.CPI: rows})


# --- tải trang -----------------------------------------------------------------------------------

def fetch(handler, url="https://a.gov/x", **kw):
    return Fetcher(frozenset({"a.gov"}), httpx.MockTransport(handler), **kw).get(url)


@pytest.mark.parametrize("status,code", [(403, "FORBIDDEN"), (404, "NOT_FOUND"), (503, "HTTP_503"),
                                         (429, "RATE_LIMITED"), (302, "HTTP_UNEXPECTED")])
def test_fetch_http_errors(status, code):
    with pytest.raises(SourceError, match=f"^{code}$"):
        fetch(lambda r: httpx.Response(status, headers={"location": "https://evil.example/"}))


def test_fetch_limits(monkeypatch):
    seen = []
    assert fetch(lambda r: seen.append(r) or httpx.Response(200, content=b"\xef\xbb\xbfok")) == "ok"
    assert seen[0].headers["user-agent"] == "calendar-client/1.0"
    for url in ("http://a.gov/x", "https://b.gov/x", "https://a.gov@b.gov/x", "https://a.gov:1/x"):
        with pytest.raises(SourceError, match="BAD_URL"):
            fetch(lambda r: httpx.Response(200), url)

    def boom(r):
        raise httpx.ConnectTimeout("bí mật trong thông điệp")
    with pytest.raises(SourceError, match="^TIMEOUT$"):
        fetch(boom)
    with pytest.raises(SourceError, match="^TIMEOUT$"):  # nhỏ giọt quá tổng thời gian
        fetch(lambda r: httpx.Response(200, content=b"x"), max_time=-1)
    monkeypatch.setattr(base, "MAX_BYTES", 10)
    with pytest.raises(SourceError, match="RESPONSE_TOO_LARGE"):
        fetch(lambda r: httpx.Response(200, content=b"x" * 11))


# --- kho -----------------------------------------------------------------------------------------

WIDE = {"start": utc(2026, 1, 1), "end": utc(2028, 1, 1)}


def test_store_versions_point_in_time(pg_repo):
    store, a, b = CalendarStore(pg_repo), entry(), entry("CPI:2027-01", utc(2027, 2, 11, 13, 30))
    assert store.sync(S.BLS_CALENDAR, [a, b], NOW) == 2
    assert store.sync(S.BLS_CALENDAR, [a, b], NOW + H) == 0  # y hệt → không thêm dòng
    moved = entry(at=utc(2027, 1, 20, 13, 30))
    assert store.sync(S.BLS_CALENDAR, [moved, b], NOW + D) == 1
    before = store.read(as_of=NOW + H, **WIDE)
    assert [r.event_at for r in before] == [a.event_at, b.event_at]
    after = store.read(as_of=NOW + D, **WIDE)
    assert [(r.event_at, r.revision) for r in after] == [(moved.event_at, 1), (b.event_at, 0)]
    assert store.read(as_of=NOW - H, **WIDE) == []
    # Dời ra ngoài khoảng hỏi → bản cũ không được hiện lại.
    assert store.read(as_of=NOW + D, start=a.event_at - H, end=a.event_at + H) == []


def test_store_removed_and_back(pg_repo):
    store, a, b = CalendarStore(pg_repo), entry(), entry("CPI:2027-01", utc(2027, 2, 11, 13, 30))
    store.sync(S.BLS_CALENDAR, [a, b], NOW)
    assert store.sync(S.BLS_CALENDAR, [b], NOW + H) == 1
    assert [r.removed for r in store.read(as_of=NOW + H, **WIDE)] == [True, False]
    assert store.sync(S.BLS_CALENDAR, [b], NOW + 2 * H) == 0  # không ghi "gỡ" lần nữa
    assert store.sync(S.BLS_CALENDAR, [a, b], NOW + 3 * H) == 1
    assert [r.removed for r in store.read(as_of=NOW + 3 * H, **WIDE)] == [False, False]
    # Đã qua thì rời danh sách là bình thường, không phải bị gỡ.
    assert store.sync(S.BLS_CALENDAR, [b], a.event_at + D) == 0


def test_store_mass_removal_writes_nothing(pg_repo):
    store = CalendarStore(pg_repo)
    many = [entry(f"CPI:{i}", utc(2027, 1, i, 13, 30)) for i in range(1, 6)]
    store.sync(S.BLS_CALENDAR, many, NOW)
    with pytest.raises(SourceInvalid, match="TOO_MANY_REMOVALS"):
        store.sync(S.BLS_CALENDAR, [entry("CPI:new"), *many[:2]], NOW + H)
    rows = store.read(as_of=NOW + D, **WIDE)
    assert len(rows) == 5 and not any(r.removed for r in rows)
    # Nguồn khác không bị coi là mất.
    assert store.sync(S.BEA_CALENDAR, [entry("GDP:x", event=E.GDP)], NOW + H) == 1


def test_store_rejects_duplicate_keys(pg_repo):
    with pytest.raises(SourceInvalid, match="DUPLICATE_EVENT"):
        CalendarStore(pg_repo).sync(S.BLS_CALENDAR, [entry(), entry()], NOW)


# --- luồng nền: nguồn chết = chưa biết -----------------------------------------------------------

class Rig:
    def __init__(self, result=1):
        self.now, self.result, self.calls = NOW, result, 0
        self.feed = OfficialFeed([Job(S.FED_CALENDAR, self._run)], clock=lambda: self.now)

    def _run(self, now):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def go(self, after=timedelta(0)):
        self.now += after
        return self.feed.run_due(S.FED_CALENDAR)

    @property
    def view(self):
        return self.feed.views()[0]


FOMC = [E.FOMC_STATEMENT, E.FOMC_PRESS_CONFERENCE, E.FOMC_MINUTES]


def test_status_lifecycle():
    r = Rig()
    assert r.view.status is MISSING  # vừa khởi động: chưa biết, dù DB có lịch cũ
    assert r.go() and r.view.status is OK
    assert not r.go(6 * H - timedelta(seconds=1)) and r.calls == 1  # chưa đến hạn
    r.result = SourceError("TIMEOUT")
    assert not r.go(timedelta(seconds=1)) and r.calls == 2
    assert (r.view.status, r.view.error) == (OK, "TIMEOUT")  # lịch 6 giờ trước vẫn dùng được
    r.now = NOW + 26 * H
    assert r.view.status is OK
    r.now += timedelta(seconds=1)
    assert r.view.status is STALE
    r.result = 0
    assert r.go() and (r.view.status, r.view.error) == (OK, None)
    r.now -= 24 * H  # đồng hồ máy chạy lùi
    assert r.view.status is STALE


def test_invalid_page_is_unknown_at_once_and_stays_until_a_good_load():
    r = Rig()
    r.go()
    r.result = SourceInvalid("FED_BAD_TIME")
    r.go(6 * H)
    assert r.view.status is INVALID
    r.result = SourceError("TIMEOUT")
    r.go(H)
    assert (r.view.status, r.view.error) == (INVALID, "TIMEOUT")
    r.result = 0
    r.go(H)
    assert r.view.status is OK


def test_backoff_and_error_codes():
    r = Rig(ValueError("chi tiết nội bộ"))
    r.go()
    assert r.view.error == "ValueError"  # chỉ loại lỗi
    waits = []
    for _ in range(8):
        waits.append((r.feed._states[S.FED_CALENDAR].next_at - r.now) // timedelta(minutes=1))
        r.go(r.feed._states[S.FED_CALENDAR].next_at - r.now)
    assert waits == [1, 2, 4, 8, 16, 32, 60, 60]


def test_unknown_events():
    everything = [e for v in of.EVENTS_OF.values() for e in v]
    assert sorted(everything) == sorted(E)  # loại mới phải có nguồn
    assert unknown_events([]) == everything
    r = Rig()
    r.go()
    assert not set(unknown_events(r.feed.views())) & set(FOMC)
    assert set(unknown_events(r.feed.views())) == {E.CPI, E.NFP, E.PCE, E.GDP}
    r.now += 27 * H
    assert set(unknown_events(r.feed.views())) == set(everything)


def test_real_jobs_wired_end_to_end(pg_repo):
    pages = {bea.ICS_URL: ICS, bea.DATES_URL: DATES}

    def handler(req):
        url = str(req.url)
        return httpx.Response(200, text=pages.get(url) or fed_get()(url))
    fetcher = Fetcher(frozenset({fed_fomc.HOST}) | bea.HOSTS, httpx.MockTransport(handler))
    store = CalendarStore(pg_repo)
    feed = OfficialFeed(of.calendar_jobs(store, fetcher, lambda: NOW), clock=lambda: NOW)
    assert all(feed.run_due(s) for s in of.EVENTS_OF)
    assert unknown_events(feed.views()) == []
    events = {r.event for r in store.read(as_of=NOW, **WIDE)}
    assert events == {E.FOMC_STATEMENT, E.FOMC_MINUTES, E.CPI, E.NFP, E.PCE, E.GDP}


def test_threads_start_and_stop():
    r = Rig()
    r.feed.start()
    r.feed.stop()
    assert r.calls <= 1 and not any(t.is_alive() for t in r.feed._threads)


# --- API -----------------------------------------------------------------------------------------

@pytest.fixture
def client(pg_repo):
    def make(feed, now=NOW):
        cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
        app = create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, official=feed,
                         clock=lambda: now, disk_paths=())
        c = TestClient(app, base_url=URL, headers={"Origin": URL})
        c.post("/api/auth/login", json={"password": PASSWORD})
        return c
    return make


def test_api_calendar(pg_repo, client):
    store = CalendarStore(pg_repo)
    store.sync(S.FED_CALENDAR, [
        entry("a", utc(2026, 12, 21, 5), E.FOMC_STATEMENT, all_day=True, tentative=True,
              flags=["TIME_NOT_POSTED"]),
        entry("b", NOW + 5 * D, E.FOMC_MINUTES), entry("c", NOW + 40 * D, E.FOMC_MINUTES)], NOW)
    r = Rig()
    r.go()
    b = client(r.feed).get("/api/official/calendar").json()
    assert not b["complete"] and set(b["unknown_events"]) == {"CPI", "NFP", "PCE", "GDP"}
    assert [e["event"] for e in b["events"]] == ["FOMC_STATEMENT", "FOMC_MINUTES"]
    assert b["events"][0]["all_day"] and b["events"][0]["tentative"]
    assert b["events"][0]["flags"] == ["TIME_NOT_POSTED"]


def test_api_dead_sources_never_look_like_no_news(client):
    b = client(None).get("/api/official/calendar").json()
    assert b["events"] == [] and b["complete"] is False
    assert set(b["unknown_events"]) == {e.value for e in E}


def test_api_status_and_auth(client):
    r = Rig(SourceInvalid("FED_BAD_TIME"))
    r.go()
    c = client(r.feed)
    assert c.get("/api/status").json()["official_sources"] == [
        {"source": "FED_CALENDAR", "status": "INVALID", "last_ok_at": None,
         "error": "FED_BAD_TIME"}]
    c.post("/api/auth/logout", json={})
    assert c.get("/api/official/calendar").status_code == 401
