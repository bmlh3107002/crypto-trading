"""API lịch kinh tế (ING-10), tin chính thức (ING-11) cho Dashboard. Chỉ đọc.

``complete`` = ``False`` khi có nguồn không khỏe: danh sách rỗng lúc đó **không** có nghĩa là không
có tin; ``unknown_events`` nêu rõ loại nào chưa biết.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from crypto_trading.common.enums import BinanceEnv, EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.common.time import Clock
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.ingestion.official_feed import OfficialFeed, unknown_events
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.storage.official import CalendarStore, NewsStore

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


class NewsOut(BaseModel):
    title: str
    summary: str
    url: str | None
    published_at: datetime | None
    #: Lúc hệ thống biết bản này; ``edited`` = nguồn đã sửa bài.
    available_at: datetime
    edited: bool


class PairNoticeOut(BaseModel):
    """``delist_at`` chỉ tin được khi ``status`` = HEALTHY; ``None`` lúc khác = chưa biết."""
    env: BinanceEnv
    symbol: str
    status: SourceStatus
    error: str | None
    delist_at: datetime | None


class NewsView(BaseModel):
    as_of: datetime
    fed_status: SourceStatus
    fed: list[NewsOut]
    #: Sàn đang bảo trì? ``None`` = **chưa biết** (không hỏi được trong 5 phút qua).
    maintenance: bool | None
    maintenance_since: datetime | None
    pairs: list[PairNoticeOut]


def router(calendar: CalendarStore, feed: OfficialFeed | None, clock: Clock,
           news: NewsStore, rules: RulesFeed | None) -> APIRouter:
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

    def source_status(source: OfficialSource) -> SourceStatus:
        views = feed.views() if feed is not None else []
        return next((v.status for v in views if v.source is source), SourceStatus.MISSING)

    @r.get("/news", response_model=NewsView)
    def official_news(limit: Annotated[int, Query(ge=1, le=50)] = 10) -> NewsView:
        now, healthy = clock(), SourceStatus.HEALTHY
        last = news.latest(OfficialSource.BINANCE_STATUS, as_of=now, limit=1)
        known = bool(last) and source_status(OfficialSource.BINANCE_STATUS) is healthy
        return NewsView(
            as_of=now, fed_status=source_status(OfficialSource.FED_NEWS),
            fed=[NewsOut(title=x.title, summary=x.summary, url=x.url, published_at=x.published_at,
                         available_at=x.available_at, edited=x.revision > 0)
                 for x in news.latest(OfficialSource.FED_NEWS, as_of=now, limit=limit)],
            maintenance=last[0].title == "MAINTENANCE" if known else None,
            maintenance_since=last[0].available_at if known else None,
            pairs=[PairNoticeOut(env=v.env, symbol=v.symbol, status=v.status, error=v.error,
                                 delist_at=v.rules.delist_at if v.rules else None)
                   for s in SYMBOLS for v in (rules.views(s) if rules is not None else [])])

    return r
