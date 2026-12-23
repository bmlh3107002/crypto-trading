"""Luật "giá chạy mạnh" (DEC-24), **đã bỏ khỏi bản chạy thật** ngày 2026-12-23 (DEC-53).

Chỉ còn để ``ct-backtest`` chạy lại ra đúng kết quả đã công bố của chiến lược v1, vốn được kiểm khi
luật này còn hiệu lực. Chiến lược mới không dùng: bài kiểm phải giống cổng chặn đang chạy.

Biên độ 15 phút = cao nhất / thấp nhất của 3 nến 5 phút liền nhau. Đạt ngưỡng → chờ tới khi 30 phút
liền không còn vượt.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

THRESHOLDS = {"BTCUSDT": Decimal("0.015"), "ETHUSDT": Decimal("0.02")}
HOLD = timedelta(minutes=30)
BAR, WINDOW = timedelta(minutes=5), 3
#: Nến đang chạy + đủ nến để xét lại cả khoảng ``HOLD``.
COUNT = HOLD // BAR + WINDOW + 1


@dataclass(frozen=True)
class Bar:
    open_time: datetime
    high: Decimal
    low: Decimal


def last_burst(bars: list[Bar], threshold: Decimal) -> datetime | None:
    """Giờ đóng của nến gần nhất mà biên độ 15 phút tính tới nến đó đạt ngưỡng."""
    for i in range(len(bars) - 1, WINDOW - 2, -1):
        w = bars[i - WINDOW + 1:i + 1]
        if max(b.high for b in w) >= min(b.low for b in w) * (1 + threshold):
            return bars[i].open_time + BAR
    return None
