"""API nhận định thị trường cho Dashboard (MKV-02). Chỉ đọc; tính tại lúc hỏi nên không bao giờ trả
nhận định đã hết hạn."""

from __future__ import annotations

from fastapi import APIRouter

from crypto_trading.common.time import Clock
from crypto_trading.contracts.market_view import MarketView
from crypto_trading.fusion.market_view import view_at
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.storage.job_log import JobLogStore


def router(jobs: JobLogStore, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api", tags=["market-view"])

    @r.get("/market-views", response_model=list[MarketView])
    def market_views() -> list[MarketView]:
        """Mỗi cặp một nhận định, cùng một lúc."""
        now = clock()
        return [view_at(jobs, s, now) for s in SYMBOLS]

    return r
