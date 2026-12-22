"""Lịch công bố GDP và PCE của BEA (ING-10).

Nguồn: gold_trading@72b7dd2 ``ingestion/sources/bea.py`` + ``docs/thiet-ke/13-bea.md`` (chỉ phần
lịch); gọi thật lại 2026-12-22. Hai file chính thức, không cần khóa, **đối chiếu nhau**: lịch ICS
(tên từng lần công bố + giờ) và ``release_dates.json``. Lệch → ``all_day`` + cờ. PCE nằm trong bản
tin "Personal Income and Outlays".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from crypto_trading.common.enums import EconomicEvent
from crypto_trading.ingestion.sources.base import (
    ET,
    MONTHS,
    CalendarEntry,
    Get,
    SourceInvalid,
    keep_from,
)

HOSTS = frozenset({"www.bea.gov", "apps.bea.gov"})
ICS_URL = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
DATES_URL = "https://apps.bea.gov/API/signup/release_dates.json"
GROUPS = {EconomicEvent.GDP: "Gross Domestic Product",
          EconomicEvent.PCE: "Personal Income and Outlays"}


@dataclass(frozen=True)
class IcsEvent:
    summary: str
    start: datetime
    all_day: bool


def _midnight(d: date) -> datetime:
    return datetime.combine(d, time(0), tzinfo=ET).astimezone(UTC)


def _start(name: str, value: str) -> tuple[datetime, bool]:
    params = dict(p.split("=", 1) for p in name.split(";")[1:] if "=" in p)
    try:
        if re.fullmatch(r"\d{8}T\d{6}Z", value):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC), False
        if re.fullmatch(r"\d{8}T\d{6}", value) and params.get("TZID") == "America/New_York":
            return (datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=ET).astimezone(UTC),
                    False)
        if re.fullmatch(r"\d{8}", value) and params.get("VALUE") == "DATE":
            return _midnight(datetime.strptime(value, "%Y%m%d").date()), True
    except ValueError:
        pass
    raise SourceInvalid("BEA_BAD_TIME")  # gồm giờ không rõ múi: không đoán


def parse_ics(text: str) -> list[IcsEvent]:
    text = re.sub(r"\n[ \t]", "", text.replace("\r\n", "\n"))  # nối dòng gập (RFC 5545)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines or lines[0] != "BEGIN:VCALENDAR" or lines[-1] != "END:VCALENDAR":
        raise SourceInvalid("BEA_NOT_ICS")
    out: list[IcsEvent] = []
    cur: dict[str, tuple[str, str]] | None = None
    for ln in lines:
        if ln == "BEGIN:VEVENT":
            if cur is not None:
                raise SourceInvalid("BEA_BAD_ICS")
            cur = {}
        elif ln == "END:VEVENT":
            if cur is None or "SUMMARY" not in cur or "DTSTART" not in cur:
                raise SourceInvalid("BEA_BAD_ICS")
            if cur.get("STATUS", ("", ""))[1].upper() != "CANCELLED":
                start, all_day = _start(*cur["DTSTART"])
                summary = re.sub(r"\\(.)", r"\1", cur["SUMMARY"][1])
                out.append(IcsEvent(re.sub(r"\s+", " ", summary).strip(), start, all_day))
            cur = None
        elif cur is not None and ":" in ln:
            name, value = ln.split(":", 1)
            base = name.split(";", 1)[0].upper()
            if base in cur and base in ("SUMMARY", "DTSTART"):
                raise SourceInvalid("BEA_BAD_ICS")
            cur[base] = (name, value.strip())
    if cur is not None or not out:
        raise SourceInvalid("BEA_BAD_ICS")
    return out


_GDP = re.compile(r"^(?:GDP|Gross Domestic Product)(?: \(|,)")
_QUARTER = re.compile(r"\b([1-4])(?:st|nd|rd|th) [Qq]uarter(?: and Year)? (\d{4})\b")
_ESTIMATE = re.compile(r"\((Advance|Second|Third|Initial|Updated) Estimate\)")
_PIO = re.compile(r"^Personal Income and Outlays, ([A-Z][a-z]+)(?: and ([A-Z][a-z]+))? (\d{4})$")


def classify(summary: str) -> tuple[EconomicEvent, str, str | None] | None:
    """(loại, kỳ, lần ước tính); bản tin khác → ``None``. Giống GDP / PCE mà không đọc được kỳ →
    lỗi, không bỏ qua."""
    if _GDP.match(summary):
        q, e = _QUARTER.findall(summary), _ESTIMATE.findall(summary)
        if len(q) != 1 or len(e) != 1:
            raise SourceInvalid("BEA_BAD_TITLE")
        return EconomicEvent.GDP, f"{q[0][1]}Q{q[0][0]}", e[0].upper()
    if summary.startswith(GROUPS[EconomicEvent.PCE]):
        m = _PIO.match(summary)
        if not m or m[1] not in MONTHS or (m[2] or m[1]) not in MONTHS:
            raise SourceInvalid("BEA_BAD_TITLE")
        a, b = MONTHS[m[1]], MONTHS[m[2] or m[1]]
        return EconomicEvent.PCE, f"{m[3]}-{a:02d}" + (f"..{m[3]}-{b:02d}" if b != a else ""), None
    return None


def parse_dates(text: str) -> dict[EconomicEvent, set[datetime]]:
    out: dict[EconomicEvent, set[datetime]] = {}
    try:
        body = json.loads(text)
        for event, title in GROUPS.items():
            times = {datetime.fromisoformat(s) for s in body[title]["release_dates"]}
            if not times or any(t.tzinfo is None for t in times):
                raise ValueError
            out[event] = {t.astimezone(UTC) for t in times}
    except (KeyError, TypeError, ValueError):
        raise SourceInvalid("BEA_BAD_DATES") from None
    return out


def build(ics: list[IcsEvent], dates: dict[EconomicEvent, set[datetime]],
          now: datetime) -> list[CalendarEntry]:
    cutoff = keep_from(now)
    out: list[CalendarEntry] = []
    days: set[tuple[EconomicEvent, date]] = set()
    for ev in ics:
        if ev.start < cutoff:
            continue  # tiêu đề cũ dạng khác không làm hỏng lần tải
        found = classify(ev.summary)
        if found is None:
            continue
        event, period, estimate = found
        day = ev.start.astimezone(ET).date()
        days.add((event, day))
        ok = not ev.all_day and ev.start in dates[event]
        out.append(CalendarEntry(
            ":".join(x for x in (event, period, estimate) if x), event,
            ev.start if ok else _midnight(day), not ok,
            {"period": period, "estimate": estimate, "flags": [] if ok else ["SOURCES_DISAGREE"]}))
    for event, times in dates.items():  # chỉ có ở file ngày → vẫn ghi: thừa còn hơn sót
        for day in sorted({t.astimezone(ET).date() for t in times if t >= cutoff}):
            if (event, day) not in days:
                out.append(CalendarEntry(f"{event}:UNMATCHED:{day}", event, _midnight(day), True,
                                         {"period": None, "estimate": None,
                                          "flags": ["SOURCES_DISAGREE"]}))
    if len({e.key for e in out}) != len(out):
        raise SourceInvalid("BEA_DUPLICATE")
    for event in GROUPS:
        if not any(e.event is event and e.event_at > now for e in out):
            raise SourceInvalid("BEA_NO_FUTURE_RELEASE")
    return out


def collect(get: Get, now: datetime) -> list[CalendarEntry]:
    return build(parse_ics(get(ICS_URL)), parse_dates(get(DATES_URL)), now)
