"""Contract nến đã đóng (ING-01).

Giá / khối lượng là ``Decimal`` đúng từng chữ số sàn trả (không qua float). ``available_at`` là lúc
nến được phép dùng để ra quyết định:

- Nạp trực tiếp / nạp bù sau khi hệ thống tắt: lúc hệ thống **thực nhận** (1-C07).
- Nạp lịch sử lần đầu (cờ ``BACKFILL``): lúc nến đóng, vì khi đó nến đã công khai; chỉ dùng để có
  lịch sử cho backtest, và cờ cho biết hệ thống không trực tiếp nhận nến này lúc đó.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.common.time import EPOCH, UtcDatetime
from crypto_trading.contracts.base import Contract

DELTAS: dict[Timeframe, timedelta] = {
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
}
Symbol = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{2,20}$")]
Price = Annotated[Decimal, Field(gt=0)]
Quantity = Annotated[Decimal, Field(ge=0)]


def is_aligned(open_time: datetime, tf: Timeframe) -> bool:
    return (open_time - EPOCH) % DELTAS[tf] == timedelta(0)


@unique
class CandleFlag(StrEnum):
    BACKFILL = "BACKFILL"  # lịch sử nạp lần đầu: available_at = lúc đóng, không phải lúc nhận
    REVISED = "REVISED"  # sàn trả giá trị khác bản đã lưu
    ZERO_VOLUME = "ZERO_VOLUME"  # không có giao dịch (bảo trì, mới niêm yết...)


class Candle(Contract):
    env: BinanceEnv
    symbol: Symbol
    timeframe: Timeframe
    open_time: UtcDatetime
    revision: Annotated[int, Field(ge=0)]
    open: Price
    high: Price
    low: Price
    close: Price
    volume: Quantity
    quote_volume: Quantity
    trades: Annotated[int, Field(ge=0)]
    taker_buy_volume: Quantity
    taker_buy_quote_volume: Quantity
    ingested_at: UtcDatetime
    available_at: UtcDatetime
    flags: frozenset[CandleFlag] = frozenset()

    @property
    def close_time(self) -> datetime:
        """Lúc nến đóng = lúc nến kế mở (Binance ghi ``closeTime`` sớm hơn 1 ms)."""
        return self.open_time + DELTAS[self.timeframe]

    @property
    def values(self) -> tuple:
        """Giá trị sàn trả — hai bản ghi cùng giờ có ``values`` khác nhau là khác nến."""
        return (self.open, self.high, self.low, self.close, self.volume, self.quote_volume,
                self.trades, self.taker_buy_volume, self.taker_buy_quote_volume)

    @model_validator(mode="after")
    def _check(self) -> Candle:
        if not is_aligned(self.open_time, self.timeframe):
            raise ValueError("open_time lệch khung")
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close):
            raise ValueError("OHLC sai")
        if self.taker_buy_volume > self.volume or self.taker_buy_quote_volume > self.quote_volume:
            raise ValueError("khối lượng taker mua lớn hơn tổng")
        if self.available_at < self.close_time:
            raise ValueError("available_at trước lúc nến đóng (nhìn trước tương lai)")
        if (self.revision > 0) != (CandleFlag.REVISED in self.flags):
            raise ValueError("revision và cờ REVISED không khớp")
        return self
