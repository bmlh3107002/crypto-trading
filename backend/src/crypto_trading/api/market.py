"""API dữ liệu thị trường cho Dashboard (DSH-02). Chỉ đọc.

``GET /api/market/candles``: nến **đã đóng**, đọc point-in-time tại thời điểm gọi. Giá trả dạng
**chuỗi** đúng từng chữ số đã lưu; giao diện chỉ đổi sang số để vẽ. Nến thiếu không được bù.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.common.time import Clock
from crypto_trading.contracts.candle import CandleFlag
from crypto_trading.ingestion.candle_feed import MARKET_ENV
from crypto_trading.ingestion.candles import Series
from crypto_trading.storage.candles import CandleStore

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


def router(store: CandleStore, clock: Clock) -> APIRouter:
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

    return r
