"""Lịch FOMC của Fed (ING-10).

Nguồn: gold_trading@72b7dd2 ``ingestion/sources/fed_fomc.py`` + ``docs/thiet-ke/12-lich-fomc.md``;
gọi thật lại 2026-12-22. Hai loại trang chính thức:

1. ``/monetarypolicy/fomccalendars.htm``: **ngày họp** mọi năm, không có giờ.
2. Lịch tháng ``/newsevents/<tháng>.htm`` (đường dẫn lấy từ trang mục lục): **giờ công bố**. Fed
   chỉ điền mục FOMC trước vài tuần; tháng xa có trang nhưng chưa có mục này.

Chưa có giờ hoặc hai trang lệch nhau → ``all_day``; **không** tự gán "2 giờ chiều như mọi khi".
Dạng lạ → ``SourceInvalid``, không ghi gì.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from crypto_trading.common.enums import EconomicEvent
from crypto_trading.ingestion.sources.base import (
    ET,
    MONTHS,
    CalendarEntry,
    Get,
    SourceInvalid,
    keep_from,
)

HOST = "www.federalreserve.gov"
BASE = f"https://{HOST}"
MEETINGS_URL = f"{BASE}/monetarypolicy/fomccalendars.htm"
INDEX_URL = f"{BASE}/newsevents/calendar.htm"
MONTH_ABBR = {m[:3]: i for m, i in MONTHS.items()}


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _month(label: str) -> int:
    n = MONTHS.get(label) or MONTH_ABBR.get(label)
    if n is None:
        raise SourceInvalid("FED_BAD_MONTH")
    return n


def _date(y: int, m: int, d: int) -> date:
    try:
        return date(y, m, d)
    except ValueError:
        raise SourceInvalid("FED_BAD_DATE") from None


# --- 1. Trang lịch họp ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Meeting:
    start: date
    end: date
    note: str | None  # vd. "notation vote"


_YEAR = re.compile(r">\s*(\d{4}) FOMC Meetings\s*<")
_ROW = re.compile(
    r'fomc-meeting__month[^"]*"[^>]*>\s*<strong>(?P<month>.*?)</strong>\s*</div>\s*'
    r'<div class="fomc-meeting__date[^"]*"[^>]*>(?P<date>.*?)</div>', re.S)
_DAYS = re.compile(r"^(\d{1,2})(?:-(\d{1,2}))?\*?(?:\s*\(([^)]{1,60})\))?$")
_LABEL = re.compile(r"^([A-Z][a-z]+)(?:/([A-Z][a-z]+))?$")


def parse_meetings(page: str) -> list[Meeting]:
    years = [(int(m.group(1)), m.start()) for m in _YEAR.finditer(page)]
    if not years:
        raise SourceInvalid("FED_NO_MEETING_TABLE")
    out: list[Meeting] = []
    for k, (year, pos) in enumerate(years):
        segment = page[pos:years[k + 1][1] if k + 1 < len(years) else len(page)]
        rows = list(_ROW.finditer(segment))
        # Đếm riêng: một dòng đổi dạng mà bị bỏ qua âm thầm = mất một cuộc họp.
        if not rows or len(rows) != len(re.findall(r'class="[^"]*fomc-meeting__month', segment)):
            raise SourceInvalid("FED_BAD_MEETING_ROW")
        for r in rows:
            label, days = _LABEL.match(_text(r["month"])), _DAYS.match(_text(r["date"]))
            if not label or not days:
                raise SourceInvalid("FED_BAD_MEETING_ROW")
            m1 = _month(label[1])
            m2 = _month(label[2]) if label[2] else m1
            start = _date(year, m1, int(days[1]))
            end = _date(year + (m2 < m1), m2, int(days[2] or days[1]))
            if not timedelta(0) <= end - start <= timedelta(days=3):
                raise SourceInvalid("FED_BAD_DATE")
            out.append(Meeting(start, end, days[3]))
    out.sort(key=lambda m: m.end)
    if len({m.end for m in out}) != len(out):
        raise SourceInvalid("FED_DUPLICATE_MEETING")
    return out


# --- 2. Lịch tháng -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Release:
    event: EconomicEvent
    at: datetime  # giờ New York
    meeting_end: date | None


_TITLE = re.compile(r'<h4 class="text-center">\s*([A-Z][a-z]+) (\d{4})\s*</h4>')
_TIME = re.compile(r"^(\d{1,2}):(\d{2}) ([ap])\.m\.$")
_CAL_ROW = re.compile(
    r'<div class="col-xs-2">\s*<p>(?P<time>.*?)</p>\s*</div>\s*'
    r'<div class="col-xs-7">(?P<body>.*?)</div>\s*'
    r'<div class="col-xs-3">\s*<p>(?P<days>.*?)</p>', re.S)
_MINUTES_OF = re.compile(r"Meeting of ([A-Z][a-z]+) (\d{1,2})(?:-(?:([A-Z][a-z]+) )?(\d{1,2}))?")
_MEETING_ON = re.compile(
    r"(?:Two|One)-day meeting, ([A-Z][a-z]+) (\d{1,2})(?: - (?:([A-Z][a-z]+) )?(\d{1,2}))?")
_LINK = re.compile(r'href="(/newsevents/(\d{4})-([a-z0-9]+)\.htm)"')


def _clock(s: str) -> time:
    m = _TIME.match(s)
    if not m or not 1 <= int(m[1]) <= 12 or int(m[2]) > 59:
        raise SourceInvalid("FED_BAD_TIME")
    return time(int(m[1]) % 12 + (12 if m[3] == "p" else 0), int(m[2]))


def _meeting_end(pattern: re.Pattern[str], body: str, near: date) -> date:
    m = pattern.search(body)
    if not m:
        raise SourceInvalid("FED_BAD_FOMC_ROW")
    month, day = _month(m[3] or m[1]), int(m[4] or m[2])
    # Trang không ghi năm: lấy năm gần nhất (biên bản tháng 1 nói về cuộc họp tháng 12 năm trước).
    return min((_date(y, month, day) for y in (near.year - 1, near.year, near.year + 1)),
               key=lambda d: abs(d - near))


def parse_month(page: str) -> tuple[date, list[Release]]:
    """(ngày đầu tháng, các mốc FOMC có giờ)."""
    t = _TITLE.search(page)
    if not t:
        raise SourceInvalid("FED_NO_MONTH_TITLE")
    month = _date(int(t[2]), _month(t[1]), 1)
    start = page.find(">FOMC Meetings")
    if start < 0:
        return month, []
    stop = page.find("cal-nojs__rowTitle", start)
    section = page[start:stop if stop > 0 else len(page)]
    rows, out = list(_CAL_ROW.finditer(section)), []
    if len(rows) != section.count('class="col-xs-7"'):  # dòng đổi dạng không được bỏ qua âm thầm
        raise SourceInvalid("FED_BAD_FOMC_ROW")
    for r in rows:
        at, body, days = _clock(_text(r["time"])), _text(r["body"]), _text(r["days"])
        if not re.fullmatch(r"\d{1,2}(\s*,\s*\d{1,2})*", days):
            raise SourceInvalid("FED_BAD_DATE")
        for d in re.findall(r"\d+", days):
            day = _date(month.year, month.month, int(d))
            if body.startswith("FOMC Minutes"):
                event, end = EconomicEvent.FOMC_MINUTES, _meeting_end(_MINUTES_OF, body, day)
            elif body.startswith("FOMC Press Conference"):
                event, end = EconomicEvent.FOMC_PRESS_CONFERENCE, None
            elif body.startswith("FOMC Meeting"):
                event, end = EconomicEvent.FOMC_STATEMENT, _meeting_end(_MEETING_ON, body, day)
            else:
                raise SourceInvalid("FED_BAD_FOMC_ROW")
            out.append(Release(event, datetime.combine(day, at, tzinfo=ET), end))
    if not out:
        raise SourceInvalid("FED_BAD_FOMC_ROW")
    return month, out


def month_links(index: str) -> dict[date, str]:
    """Tháng → đường dẫn. Không tự dựng địa chỉ: Fed đặt tên không đều (``2026-04``,
    ``2026-august``)."""
    out: dict[date, str] = {}
    names = {m.lower(): i for m, i in MONTHS.items()}
    for path, year, name in _LINK.findall(index):
        n = int(name) if name.isdigit() else names.get(name, 0)
        if 1 <= n <= 12:
            out[date(int(year), n, 1)] = path
    if not out:
        raise SourceInvalid("FED_NO_MONTH_LINK")
    return out


# --- 3. Ghép -------------------------------------------------------------------------------------

def build(meetings: list[Meeting], releases: list[Release], now: datetime) -> list[CalendarEntry]:
    cutoff = keep_from(now).astimezone(ET).date()
    statements: dict[date, list[Release]] = {}
    for r in releases:
        if r.event is EconomicEvent.FOMC_STATEMENT and r.meeting_end is not None:
            statements.setdefault(r.meeting_end, []).append(r)
    posted = {(r.at.year, r.at.month) for r in releases}
    known = {m.end for m in meetings}
    out: list[CalendarEntry] = []

    def statement(end: date, at: datetime | None, detail: dict) -> None:
        when = at or datetime.combine(end, time(0), tzinfo=ET)
        out.append(CalendarEntry(f"FOMC_STATEMENT:{end}", EconomicEvent.FOMC_STATEMENT,
                                 when.astimezone(UTC), at is None, detail))
    for i, m in enumerate(meetings):
        if m.end < cutoff:
            continue
        found = statements.get(m.end, [])
        ok = len(found) == 1 and found[0].at.date() == m.end
        flags = [] if ok else ["SOURCES_DISAGREE" if found or (m.end.year, m.end.month) in posted
                               else "TIME_NOT_POSTED"]
        # Fed: ngày họp là dự kiến cho tới khi được xác nhận ở cuộc họp ngay trước.
        tentative = i > 0 and datetime.combine(meetings[i - 1].end, time(23, 59), tzinfo=ET) > now
        statement(m.end, found[0].at if ok else None,
                  {"tentative": tentative, "note": m.note, "flags": flags})
    extra = {"tentative": False, "note": None, "flags": ["SOURCES_DISAGREE"]}
    for end in statements:
        if end not in known and end >= cutoff:  # thừa còn hơn sót
            statement(end, None, extra)
    for r in releases:
        if r.event is not EconomicEvent.FOMC_STATEMENT and r.at.date() >= cutoff:
            out.append(CalendarEntry(f"{r.event}:{r.at.date()}", r.event, r.at.astimezone(UTC),
                                     False, {"flags": []}))
    if not any(e.event is EconomicEvent.FOMC_STATEMENT and e.event_at > now for e in out):
        raise SourceInvalid("FED_NO_FUTURE_MEETING")
    return out


def collect(get: Get, now: datetime) -> list[CalendarEntry]:
    meetings = parse_meetings(get(MEETINGS_URL))
    today = now.astimezone(ET).date()
    last_month = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    links, releases = month_links(get(INDEX_URL)), []
    if today.replace(day=1) not in links:
        raise SourceInvalid("FED_NO_MONTH_LINK")
    for month, path in sorted(links.items()):
        if month < last_month:
            continue
        got, found = parse_month(get(BASE + path))
        if got != month:
            raise SourceInvalid("FED_MONTH_MISMATCH")
        releases += found
    return build(meetings, releases, now)
