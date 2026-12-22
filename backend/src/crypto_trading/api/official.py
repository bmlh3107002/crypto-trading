"""API lịch kinh tế (ING-10) cho Dashboard. Chỉ đọc.

``complete`` = ``False`` khi có nguồn không khỏe: danh sách rỗng lúc đó **không** có nghĩa là không
có tin; ``unknown_events`` nêu rõ loại nào chưa biết.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from crypto_trading.common.enums import EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.common.time import Clock
from crypto_trading.ingestion.official_feed import OfficialFeed, unknown_events
from crypto_trading.storage.official import CalendarStore

#: Vẫn hiện sự kiện vừa qua chừng này: đủ để sự kiện cả ngày hiện tới hết ngày New York (ngày đổi
#: giờ mùa đông dài 25 giờ).
LOOKBACK = timedelta(hours=25)


class OfficialSourceView(BaseModel):
    source: OfficialSource
    status: SourceStatus
    last_ok_at: datetime | None
    error: str | None


class CalendarEventOut(BaseModel):
    """``all_day``: chưa chắc giờ, ``event_at`` = 0:00 giờ New York. ``removed``: đã biến mất khỏi
    lịch của nguồn (hoãn / hủy)."""
    source: OfficialSource
    event: EconomicEvent
    event_at: datetime
    all_day: bool
    removed: bool
    tentative: bool
    period: str | None
    estimate: str | None
    flags: list[str]


class CalendarOut(BaseModel):
    as_of: datetime
    complete: bool
    unknown_events: list[EconomicEvent]
    events: list[CalendarEventOut]


def router(calendar: CalendarStore, feed: OfficialFeed | None, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/official", tags=["official"])

    @r.get("/calendar", response_model=CalendarOut)
    def economic_calendar(days: Annotated[int, Query(ge=1, le=90)] = 30) -> CalendarOut:
        now = clock()
        unknown = unknown_events(feed.views() if feed is not None else [])
        rows = calendar.read(as_of=now, start=now - LOOKBACK, end=now + timedelta(days=days))
        return CalendarOut(
            as_of=now, complete=not unknown, unknown_events=unknown,
            events=[CalendarEventOut(
                source=x.source, event=x.event, event_at=x.event_at, all_day=x.all_day,
                removed=x.removed, tentative=bool(x.detail.get("tentative")),
                period=x.detail.get("period"), estimate=x.detail.get("estimate"),
                flags=x.detail.get("flags", [])) for x in rows])

    return r
