"""API kết quả phân tích cho Dashboard (ANA-02, REG-01). Chỉ đọc, chỉ mô tả.

Trả kết quả **mới nhất** của đúng phiên bản đang chạy, kèm trạng thái **tại lúc hỏi**: kết quả tốt
nhưng đã hết hạn là ``STALE``, không bao giờ trông như còn mới.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel

from crypto_trading.analysts import regime, technical
from crypto_trading.api.market import SymbolParam
from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.common.time import Clock
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.storage.job_log import JobLogStore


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


class AnalysisView(BaseModel):
    """``status`` khác HEALTHY → không được dùng; ``features`` nếu có chỉ là số cũ."""
    symbol: str
    timeframe: Timeframe
    version: str
    status: SourceStatus
    #: Giờ đóng của nến cuối đã dùng; ``None`` = chưa có kết quả nào.
    as_of: datetime | None = None
    computed_at: datetime | None = None
    expires_at: datetime | None = None
    bars: int = 0
    #: Chất lượng dữ liệu đầu vào, không phải xác suất.
    data_quality: float = 0
    drivers: list[str] = []
    risk_flags: list[str] = []
    quality_flags: list[str] = []


class TechnicalView(AnalysisView):
    features: TechnicalFeatures | None = None


class RegimeView(AnalysisView):
    features: RegimeFeatures | None = None


def router(jobs: JobLogStore, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/analysis", tags=["analysis"])

    def latest(analyst: str, version: str, timeframe: Timeframe, symbol: str) -> dict[str, Any]:
        base = {"symbol": symbol, "timeframe": timeframe, "version": version}
        raw = jobs.last_result(analyst, version, symbol)
        if raw is None:
            return base | {"status": SourceStatus.MISSING}
        o = AnalystOutput.model_validate(raw)
        status = o.status
        if status is SourceStatus.HEALTHY and not o.usable_at(clock()):
            status = SourceStatus.STALE
        return base | {
            "status": status, "as_of": o.as_of, "computed_at": o.computed_at,
            "expires_at": o.expires_at, "bars": o.input["bars"], "data_quality": o.data_quality,
            "drivers": list(o.drivers), "risk_flags": list(o.risk_flags),
            "quality_flags": list(o.quality_flags), "features": o.features or None}

    @r.get("/technical", response_model=TechnicalView)
    def technical_view(symbol: SymbolParam) -> TechnicalView:
        return TechnicalView.model_validate(
            latest(technical.ANALYST, technical.VERSION, technical.TIMEFRAME, symbol))

    @r.get("/regime", response_model=RegimeView)
    def regime_view(symbol: SymbolParam) -> RegimeView:
        return RegimeView.model_validate(
            latest(regime.ANALYST, regime.VERSION, regime.TIMEFRAME, symbol))

    return r
