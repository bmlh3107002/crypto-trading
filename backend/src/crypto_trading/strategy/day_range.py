"""Luật ``range-1``: phá khung đầu ngày trên nến H4 (EXE-08, DEC-88). Văn bản người dùng duyệt
2026-12-24: ``docs/thiet-ke/32-thu-nhieu-chien-luoc-demo.md``.

Khung là nến 00:00–04:00 UTC (7–11 giờ sáng VN). Nến đầu tiên sau đó đóng ngoài khung là tín hiệu;
mỗi cặp tối đa một tín hiệu mỗi ngày.

**Chưa kiểm trên dữ liệu cũ, không có bằng chứng là có lãi.** Chỉ chạy bằng tiền giả trên sàn demo
để thử máy móc.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from crypto_trading.common.enums import Side
from crypto_trading.contracts.candle import DELTAS, Candle
from crypto_trading.contracts.strategy import StrategyResult
from crypto_trading.risk.budget import day_start
from crypto_trading.strategy import h4
from crypto_trading.strategy.breakout import TIMEFRAME

STRATEGY = "range-1"
#: Nến thứ mấy sau khung còn được vào. Nến cuối ngày đóng đúng giờ thoát nên không vào.
LAST = 4
DRIFT_ATR, DRIFT_STOP = Decimal("0.5"), Decimal("0.5")
DAY = timedelta(days=1)


def look(rows: Sequence[Candle], a: Decimal) -> h4.Found:
    opened, close = rows[-1].open_time, rows[-1].close
    n = (opened - day_start(opened)) // DELTAS[TIMEFRAME]
    box = rows[-1 - n]
    signal = None
    if 1 <= n <= LAST and all(box.low <= c.close <= box.high for c in rows[-n:-1]):
        signal = Side.LONG if close > box.high else Side.SHORT if close < box.low else None
    if signal is None:
        return h4.Found(box.high, box.low)
    level, stop = (box.high, box.low) if signal is Side.LONG else (box.low, box.high)
    return h4.Found(box.high, box.low, signal, level=level, stop=stop,
                    max_drift=min(DRIFT_ATR * a, DRIFT_STOP * abs(close - stop)))


def evaluate(rows: Sequence[Candle], *, symbol: str, now: datetime) -> StrategyResult:
    return h4.judge(rows, strategy=STRATEGY, look=look, symbol=symbol, now=now)


def exit_at(bar_close: datetime) -> datetime:
    """7 giờ sáng hôm sau, giờ VN."""
    return day_start(bar_close) + DAY
