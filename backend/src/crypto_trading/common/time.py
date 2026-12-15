"""Kiểu thời gian dùng trong contract. Mọi thời gian lưu trữ / API dùng UTC.

Nguồn: gold_trading@72b7dd2 ``backend/src/gold_trading/common/time.py``
(chỉ phần kiểu ``UtcDatetime``; tiện ích còn lại thuộc CORE-04).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator


def _require_utc(value: datetime) -> datetime:
    # Datetime không có múi giờ là mơ hồ (giờ máy? giờ server Binance?) → từ chối, không đoán.
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime phải có timezone (UTC)")
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_require_utc)]
"""Datetime bắt buộc có timezone, luôn chuẩn hóa về UTC."""
