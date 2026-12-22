"""API kết quả phân tích cho Dashboard (ANA-02, REG-01, EVT-01, POS-01, NWS-01). Chỉ đọc, chỉ mô tả.

Trả kết quả **mới nhất** của đúng phiên bản đang chạy, kèm trạng thái **tại lúc hỏi**: kết quả tốt
nhưng đã hết hạn là ``STALE``, không bao giờ trông như còn mới.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel

from crypto_trading.analysts import event, news, positioning, regime, technical
from crypto_trading.api.market import SymbolParam
from crypto_trading.common.enums import EconomicEvent, OfficialSource, SourceStatus, Timeframe
from crypto_trading.common.time import Clock
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.official import NewsStore


class LevelOut(BaseModel):
    low: float
    high: float
    touches: int
    distance_atr: float


class SwingOut(BaseModel):
    kind: Literal["HIGH", "LOW"]
    open_time: datetime
    price: float


class HigherOut(BaseModel):
    """``trend`` là ``None`` khi khung này chưa biết; ``reasons`` nói vì sao."""
    timeframe: Timeframe
    status: SourceStatus
    reasons: list[str]
    as_of: datetime | None
    trend: Literal["UP", "DOWN", "FLAT"] | None
    ema20: float | None
    ema50: float | None


class TechnicalFeatures(BaseModel):
    close: float
    alignment: Literal["ALIGNED", "PARTIAL", "AGAINST", "UNKNOWN", "NO_TREND"]
    higher: list[HigherOut]
    trend: Literal["UP", "DOWN", "FLAT"]
    structure: Literal["BULLISH", "BEARISH", "MIXED", "UNKNOWN"]
    ema20: float
    ema50: float
    rsi14: float
    atr14: float
    atr_pct: float
    vol_ratio: float
    support: LevelOut | None
    resistance: LevelOut | None
    swings: list[SwingOut]


class RegimeFeatures(BaseModel):
    close: float
    regime: Literal["TREND", "RANGE", "HIGH_VOL"]
    #: Chỉ có khi ``TREND``; ``TREND`` mà ``None`` = chưa rõ hướng.
    direction: Literal["UP", "DOWN"] | None
    #: ADX hoặc biến động đang sát ngưỡng: nhãn dễ đổi.
    near_threshold: bool
    bars_in_regime: int
    #: ``None`` = đã quá 7 ngày.
    regime_since: datetime | None
    previous_regime: Literal["TREND", "RANGE", "HIGH_VOL"] | None
    bars_in_direction: int | None
    direction_since: datetime | None
    adx14: float
    plus_di: float
    minus_di: float
    atr14: float
    atr_pct: float
    vol_ratio: float


class EconomicEventOut(BaseModel):
    """``phase`` tính lúc hỏi: ``AHEAD`` chưa tới khoảng chặn, ``BLOCKING`` đang trong khoảng chặn,
    ``DONE`` đã qua khoảng chặn. ``time_known`` sai: ``event_at`` chỉ là 0:00 giờ New York."""
    source: OfficialSource
    key: str
    event: EconomicEvent
    period: str | None
    estimate: str | None
    importance: Literal["HIGH", "MEDIUM"]
    event_at: datetime
    time_known: bool
    block_from: datetime
    block_until: datetime
    phase: Literal["AHEAD", "BLOCKING", "DONE"]


class EventFeatures(BaseModel):
    #: Từ 24 giờ trước tới 7 ngày sau lúc phân tích, cũ → mới.
    events: list[EconomicEventOut]
    calendar_until: datetime


Move = Literal["UP", "DOWN", "FLAT"]
Level = Literal["HIGH", "NORMAL", "LOW"]


class PositioningFeatures(BaseModel):
    """Thay đổi tính bằng % trong 24 giờ. ``*_long`` là phần trong tổng (0–1); ``*_rank`` là phần
    số giờ trong 28 ngày qua có số thấp hơn lúc này."""
    price: float
    price_change_24h: float
    price_move: Move
    open_interest: float
    oi_change_24h: float
    oi_move: Move
    global_long: float
    global_long_rank: float
    global_long_level: Level
    top_long: float
    top_long_rank: float
    top_long_level: Level
    #: Phần thu ở kỳ gần nhất (0,0001 = 0,01 %); ``funding_8h`` là quy về 8 giờ.
    funding_rate: float
    funding_at: datetime
    funding_interval_hours: int
    funding_8h: float
    funding_level: Literal["NEGATIVE", "NORMAL", "HIGH"]


class FedNewsOut(BaseModel):
    """``hold_until`` chỉ có ở thông cáo **ngoài lịch** (DEC-26); ``holding`` tính lúc hỏi.
    ``title`` / ``url`` lấy từ kho tin, không nằm trong kết quả phân tích."""
    key: str
    kind: news.NewsKind
    typical_move: Literal["BIG", "USUAL", "UNKNOWN"]
    title: str | None
    url: str | None
    published_at: datetime | None
    known_at: datetime
    hold_until: datetime | None
    holding: bool


class NewsFeatures(BaseModel):
    #: 7 ngày trước lúc phân tích, mới → cũ.
    items: list[FedNewsOut]


class ResultView(BaseModel):
    """``status`` khác HEALTHY → không được dùng; ``features`` nếu có chỉ là số cũ."""
    version: str
    status: SourceStatus
    #: Nến: giờ đóng của nến cuối đã dùng. ``None`` = chưa có kết quả nào.
    as_of: datetime | None = None
    computed_at: datetime | None = None
    expires_at: datetime | None = None
    #: Chất lượng dữ liệu đầu vào, không phải xác suất.
    data_quality: float = 0
    drivers: list[str] = []
    risk_flags: list[str] = []
    quality_flags: list[str] = []


class AnalysisView(ResultView):
    """Kết quả từ nến của một cặp."""
    symbol: str
    timeframe: Timeframe
    bars: int = 0


class TechnicalView(AnalysisView):
    features: TechnicalFeatures | None = None


class RegimeView(AnalysisView):
    features: RegimeFeatures | None = None


class EventView(ResultView):
    """Chung cho mọi cặp."""
    features: EventFeatures | None = None


class FedNewsView(ResultView):
    """Chung cho mọi cặp."""
    features: NewsFeatures | None = None


class PositioningView(ResultView):
    """Kết quả từ số liệu vị thế mỗi giờ của một cặp."""
    symbol: str
    #: Số giờ đã so trong 28 ngày.
    hours: int = 0
    features: PositioningFeatures | None = None


def router(jobs: JobLogStore, news_store: NewsStore, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/analysis", tags=["analysis"])

    def latest(analyst: str, version: str, symbol: str | None,
               now: datetime) -> tuple[dict[str, Any], AnalystOutput | None]:
        raw = jobs.last_result(analyst, version, symbol)
        if raw is None:
            return {"version": version, "status": SourceStatus.MISSING}, None
        o = AnalystOutput.model_validate(raw)
        status = o.status
        if status is SourceStatus.HEALTHY and not o.usable_at(now):
            status = SourceStatus.STALE
        return {
            "version": version, "status": status, "as_of": o.as_of, "computed_at": o.computed_at,
            "expires_at": o.expires_at, "data_quality": o.data_quality,
            "drivers": list(o.drivers), "risk_flags": list(o.risk_flags),
            "quality_flags": list(o.quality_flags), "features": o.features or None}, o

    def of_pair(analyst: str, version: str, timeframe: Timeframe, symbol: str) -> dict[str, Any]:
        view, o = latest(analyst, version, symbol, clock())
        return view | {"symbol": symbol, "timeframe": timeframe,
                       "bars": o.input["bars"] if o else 0}

    @r.get("/technical", response_model=TechnicalView)
    def technical_view(symbol: SymbolParam) -> TechnicalView:
        return TechnicalView.model_validate(
            of_pair(technical.ANALYST, technical.VERSION, technical.TIMEFRAME, symbol))

    @r.get("/regime", response_model=RegimeView)
    def regime_view(symbol: SymbolParam) -> RegimeView:
        return RegimeView.model_validate(
            of_pair(regime.ANALYST, regime.VERSION, regime.TIMEFRAME, symbol))

    @r.get("/positioning", response_model=PositioningView)
    def positioning_view(symbol: SymbolParam) -> PositioningView:
        view, o = latest(positioning.ANALYST, positioning.VERSION, symbol, clock())
        return PositioningView.model_validate(
            view | {"symbol": symbol, "hours": o.input["hours"] if o else 0})

    @r.get("/events", response_model=EventView)
    def event_view() -> EventView:
        now = clock()
        view, o = latest(event.ANALYST, event.VERSION, None, now)
        if o is not None and o.features:
            def phase(e: dict[str, Any]) -> str:
                if now < datetime.fromisoformat(e["block_from"]):
                    return "AHEAD"
                return "BLOCKING" if now < datetime.fromisoformat(e["block_until"]) else "DONE"
            view["features"] = o.features | {
                "events": [e | {"phase": phase(e)} for e in o.features["events"]]}
        return EventView.model_validate(view)

    @r.get("/news", response_model=FedNewsView)
    def news_view() -> FedNewsView:
        now = clock()
        view, o = latest(news.ANALYST, news.VERSION, None, now)
        if o is not None and o.features:
            # Đúng bản tin mà lần phân tích đã đọc, không phải bản sửa về sau.
            text = {n.key: {"title": n.title, "url": n.url} for n in news_store.latest(
                OfficialSource.FED_NEWS, as_of=o.as_of, limit=news.READ)}

            def item(i: dict[str, Any]) -> dict[str, Any]:
                hold = i["hold_until"]
                return ({"title": None, "url": None} | i | text.get(i["key"], {})
                        | {"holding": hold is not None and now < datetime.fromisoformat(hold)})
            view["features"] = {"items": [item(i) for i in o.features["items"]]}
        return FedNewsView.model_validate(view)

    return r
