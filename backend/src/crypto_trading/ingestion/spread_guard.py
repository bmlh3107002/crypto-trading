"""Chênh lệch mua / bán giãn mạnh (FAST-03, DEC-27), từ giá sống trong bộ nhớ.

- Xét **trung vị 10 giây** (gồm báo giá mới nhất), đúng cách đã đo để chọn ngưỡng (nhật ký GĐ2,
  2026-12-22): cú giãn 1–2 giây không làm cổng bật / tắt liên tục. Vì vậy cú giãn ngắn **không** bị
  bắt ở đây; lúc gửi lệnh (GĐ9) phải xét thêm chênh lệch tức thời.
- Đạt ngưỡng → chặn tới khi ``HOLD`` liền không còn vượt. Mất giá giữa lúc đang giữ → không biết
  khoảng đó có giãn không, nên đếm lại từ đầu khi có giá.
- Giờ là giờ sự kiện của sàn. Bên gọi chỉ đưa vào giá còn mới, theo thứ tự giờ không lùi. Mất giá
  thì ``PRICE_STALE`` lo. Khởi động lại thì quên đợt đang giữ (tối đa ``HOLD``).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

#: DEC-27: phần vạn của giá giữa (1 = 0,01 %), chung cho mọi cặp.
LIMIT_BPS = Decimal(1)
WINDOW = timedelta(seconds=10)
HOLD = timedelta(seconds=60)


@dataclass(frozen=True)
class WideSpread:
    """``until`` = ``None``: vẫn đang giãn, chưa bắt đầu đếm ``HOLD``."""
    until: datetime | None


class SpreadGuard:
    """Trạng thái của một cặp. Không tự khóa luồng: ``LivePrices`` giữ khóa."""

    def __init__(self) -> None:
        self._recent: deque[tuple[datetime, Decimal]] = deque()
        self._wide_at: datetime | None = None  # lần cuối còn tính là giãn

    def add(self, at: datetime, bps: Decimal) -> None:
        q = self._recent
        gap = bool(q) and at - q[-1][0] > WINDOW
        q.append((at, bps))
        while q[0][0] <= at - WINDOW:
            q.popleft()
        values = sorted(v for _, v in q)
        # Số mẫu chẵn → lấy số lớn hơn trong hai số giữa: hướng an toàn.
        wide = values[len(values) // 2] >= LIMIT_BPS
        held = self._wide_at is not None
        if wide or (held and gap):
            self._wide_at = at
        elif held and at >= self._wide_at + HOLD:
            self._wide_at = None

    def read(self, now: datetime) -> WideSpread | None:
        if self._wide_at is None:
            return None
        if self._recent[-1][0] == self._wide_at:
            return WideSpread(None)
        until = self._wide_at + HOLD
        return WideSpread(until) if now < until else None
