"""API dữ liệu thị trường cho Dashboard (DSH-02). Chỉ đọc.

``GET /api/market/candles``: nến **đã đóng**, đọc point-in-time tại thời điểm gọi. Giá trả dạng
**chuỗi** đúng từng chữ số đã lưu; giao diện chỉ đổi sang số để vẽ. Nến thiếu không được bù.

``GET /api/market/live``: giá sống trong bộ nhớ, **mỗi phần kèm trạng thái riêng**.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from crypto_trading.common.enums import BinanceEnv, Metric, SourceStatus, Timeframe
from crypto_trading.common.time import Clock
from crypto_trading.contracts.candle import CandleFlag
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.ingestion.candle_feed import MARKET_ENV
from crypto_trading.ingestion.candles import Series
from crypto_trading.ingestion.live import LiveFeed
from crypto_trading.ingestion.positioning import Group, PositioningFeed
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.market_facts import SpreadStore, SpreadSummary
from crypto_trading.storage.metrics import MetricStore, Point

SPREAD_WINDOW = timedelta(hours=1)
SymbolParam = Literal["BTCUSDT", "ETHUSDT"]


class CandleOut(BaseModel):
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    flags: list[CandleFlag]


class CandlesView(BaseModel):
    env: BinanceEnv
    symbol: str
    timeframe: Timeframe
    as_of: datetime
    candles: list[CandleOut]


class QuoteOut(BaseModel):
    at: datetime
    bid: Decimal
    ask: Decimal
    spread_bps: Decimal


class MarkOut(BaseModel):
    at: datetime
    mark: Decimal
    index: Decimal
    funding_rate: Decimal
    next_funding_at: datetime


class RunningBarOut(BaseModel):
    at: datetime
    timeframe: Timeframe
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


class LiveView(BaseModel):
    """Nến ``bar`` **chưa đóng**: chỉ để xem, không bao giờ dùng để ra quyết định."""
    env: BinanceEnv
    symbol: str
    quote: QuoteOut | None
    quote_status: SourceStatus
    mark: MarkOut | None
    mark_status: SourceStatus
    bar: RunningBarOut | None
    bar_status: SourceStatus
    #: Mã lỗi của kết nối WebSocket nào đang hỏng (rỗng = không lỗi).
    errors: list[str]


class RulesOut(BaseModel):
    """Bộ lọc của một sàn. Chỉ dùng được khi ``status`` = HEALTHY."""
    env: BinanceEnv
    symbol: str
    status: SourceStatus
    error: str | None
    checked_at: datetime | None
    known_since: datetime | None
    rules: SymbolRules | None


class SpreadOut(BaseModel):
    """Chênh lệch đã ghi trong ``window_minutes`` phút qua."""
    symbol: str
    window_minutes: int
    minutes: int
    samples: int
    avg_bps: Decimal | None
    max_bps: Decimal | None


class GroupOut(BaseModel):
    group: Group
    status: SourceStatus
    last_at: datetime | None
    missing: int
    error: str | None


class PositioningOut(BaseModel):
    """Số mới nhất **đã biết** của từng loại; ``None`` = chưa có. Tỷ lệ long là phần trong tổng
    (0–1). ``oi_change_24h``: thay đổi open interest (theo coin) so với đúng 24 giờ trước."""
    symbol: str
    groups: list[GroupOut]
    funding_rate: Decimal | None
    funding_at: datetime | None
    funding_interval_hours: int | None
    #: |funding| ≥ 0,1 % một kỳ (10 lần mức thường 0,01 %). Chỉ để hiển thị, không phải tín hiệu.
    funding_unusual: bool
    open_interest: Decimal | None
    open_interest_value: Decimal | None
    oi_change_24h: Decimal | None
    global_long: Decimal | None
    top_account_long: Decimal | None
    top_position_long: Decimal | None


FUNDING_UNUSUAL = Decimal("0.001")


def router(store: CandleStore, clock: Clock, live: LiveFeed | None = None,
           rules_feed: RulesFeed | None = None, spreads: SpreadStore | None = None,
           positioning: PositioningFeed | None = None,
           metrics: MetricStore | None = None) -> APIRouter:
    r = APIRouter(prefix="/api/market", tags=["market"])

    @r.get("/candles", response_model=CandlesView)
    def candles(symbol: SymbolParam, timeframe: Timeframe,
                limit: Annotated[int, Query(ge=1, le=1500)] = 500) -> CandlesView:
        now = clock()
        rows = store.read(Series(MARKET_ENV, symbol, timeframe), as_of=now, limit=limit)
        return CandlesView(
            env=MARKET_ENV, symbol=symbol, timeframe=timeframe, as_of=now,
            candles=[CandleOut(open_time=c.open_time, open=c.open, high=c.high, low=c.low,
                               close=c.close, volume=c.volume, flags=sorted(c.flags))
                     for c in rows])

    @r.get("/live", response_model=LiveView)
    def live_prices(symbol: SymbolParam, timeframe: Timeframe) -> LiveView:
        if live is None:
            missing = SourceStatus.MISSING
            return LiveView(env=MARKET_ENV, symbol=symbol, quote=None, quote_status=missing,
                            mark=None, mark_status=missing, bar=None, bar_status=missing,
                            errors=["DISABLED"])
        q, qs = live.prices.quote(symbol)
        m, ms = live.prices.mark(symbol)
        b, bs = live.prices.bar(symbol, timeframe)
        return LiveView(
            env=MARKET_ENV, symbol=symbol, quote_status=qs, mark_status=ms, bar_status=bs,
            quote=QuoteOut(at=q.at, bid=q.bid, ask=q.ask, spread_bps=round(q.spread_bps, 3))
            if q else None,
            mark=MarkOut(**vars(m)) if m else None, bar=RunningBarOut(**vars(b)) if b else None,
            errors=[f"{s.route}:{s.state.error}" for s in live.streams if s.state.error])

    @r.get("/rules", response_model=list[RulesOut])
    def rules(symbol: SymbolParam) -> list[RulesOut]:
        return [RulesOut(**vars(v)) for v in rules_feed.views(symbol)] if rules_feed else []

    @r.get("/spread", response_model=SpreadOut)
    def spread(symbol: SymbolParam) -> SpreadOut:
        s = spreads.summary(MARKET_ENV, symbol, now=clock(), window=SPREAD_WINDOW) \
            if spreads else SpreadSummary(0, 0, None, None)
        return SpreadOut(symbol=symbol, window_minutes=SPREAD_WINDOW // timedelta(minutes=1),
                         **vars(s))

    @r.get("/positioning", response_model=PositioningOut)
    def positions(symbol: SymbolParam) -> PositioningOut:
        now = clock()

        def last(m: Metric, at: datetime | None = None) -> Point | None:
            rows = metrics.read(MARKET_ENV, symbol, m, as_of=now, at=at) if metrics else []
            return rows[-1] if rows else None

        def value(m: Metric) -> Decimal | None:
            p = last(m)
            return p.value if p else None
        funding, oi = last(Metric.FUNDING_RATE), last(Metric.OPEN_INTEREST)
        before = last(Metric.OPEN_INTEREST, oi.at - timedelta(days=1)) if oi else None
        step = positioning.intervals.get(symbol) if positioning else None
        return PositioningOut(
            symbol=symbol,
            groups=[GroupOut(**vars(v)) for v in positioning.views(symbol)] if positioning else [],
            funding_rate=funding.value if funding else None,
            funding_at=funding.at if funding else None,
            funding_interval_hours=step // timedelta(hours=1) if step else None,
            funding_unusual=funding is not None and abs(funding.value) >= FUNDING_UNUSUAL,
            open_interest=oi.value if oi else None,
            open_interest_value=value(Metric.OPEN_INTEREST_VALUE),
            oi_change_24h=round(oi.value / before.value - 1, 6) if oi and before else None,
            global_long=value(Metric.GLOBAL_LONG_ACCOUNT),
            top_account_long=value(Metric.TOP_LONG_ACCOUNT),
            top_position_long=value(Metric.TOP_LONG_POSITION))

    return r
