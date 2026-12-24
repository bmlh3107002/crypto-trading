"""Bot tiền giả chạy lần lượt mỗi tuần một luật (EXE-08, DEC-89).

Bot chỉ giữ một lệnh một lúc nên các luật không chạy chung được: luật nhiều tín hiệu chiếm hết chỗ,
và ``reversal-1`` hay ra tín hiệu ngược chiều đúng lúc ``breakout-1`` đang giữ lệnh.

Lượt tính thẳng từ giờ, không lưu ở đâu, nên sập máy hay tắt bot lâu vẫn đúng lượt.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from crypto_trading.strategy import breakout, day_range, reversal

ORDER = (breakout.STRATEGY, reversal.STRATEGY, day_range.STRATEGY)
#: Tuần đầu của vòng đầu: thứ Hai 04/01/2027, 7 giờ sáng VN.
FIRST = datetime(2027, 1, 4, tzinfo=UTC)
WEEK = timedelta(days=7)

#: Luật có giờ tự đóng: giờ nến tín hiệu đóng → giờ phải ra. ``breakout-1`` chỉ ra theo SL.
EXIT_AT: dict[str, Callable[[datetime], datetime]] = {
    reversal.STRATEGY: reversal.exit_at, day_range.STRATEGY: day_range.exit_at}


def turn(at: datetime) -> str:
    """Luật tới lượt ở lúc ``at``. Tín hiệu xét theo giờ **nến đóng**: nến đóng đúng 7 giờ sáng
    thứ Hai là của tuần mới."""
    return ORDER[(at - FIRST) // WEEK % len(ORDER)]


def ends(at: datetime) -> datetime:
    """Lúc đổi sang luật kế tiếp."""
    return FIRST + ((at - FIRST) // WEEK + 1) * WEEK


def exit_at(strategy: str, bar_close: datetime) -> datetime | None:
    rule = EXIT_AT.get(strategy)
    return rule(bar_close) if rule is not None else None
