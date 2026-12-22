"""Mô hình sự kiện (ORC-01): "hệ thống vừa biết một dữ liệu mới".

Nguồn: gold_trading@72b7dd2 ``orchestrator/model.py`` (khóa băm, thứ tự nhân quả). Khác: loại sự
kiện của crypto; ``occurred_at`` không bao giờ sau ``known_at``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum, unique
from typing import Any

from crypto_trading.common.time import ensure_utc

MAX_SUBJECT, MAX_VERSION = 128, 64


@unique
class EventType(StrEnum):
    CANDLE_CLOSED = "CANDLE_CLOSED"
    METRIC_UPDATED = "METRIC_UPDATED"  # funding, open interest, long/short
    CALENDAR_UPDATED = "CALENDAR_UPDATED"  # lịch đổi, không phải "tới giờ ra tin"
    NEWS_PUBLISHED = "NEWS_PUBLISHED"  # tin Fed
    EXCHANGE_STATUS = "EXCHANGE_STATUS"  # Binance bắt đầu / hết bảo trì
    RULES_CHANGED = "RULES_CHANGED"  # bộ lọc sàn, gồm lịch gỡ cặp
    SOURCE_RECOVERED = "SOURCE_RECOVERED"  # nguồn tin Fed từ "chưa biết" thành đọc được


@dataclass(frozen=True)
class Event:
    """``subject`` = cái gì, ``version`` = bản nào của nó. ``known_at`` = lúc hệ thống biết.
    ``payload`` chỉ là tham chiếu về dòng gốc, không chép giá trị hay nội dung tin."""
    event_type: EventType
    subject: str
    version: str
    occurred_at: datetime
    known_at: datetime
    payload: dict[str, Any] = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        for name in ("occurred_at", "known_at"):
            object.__setattr__(self, name, ensure_utc(getattr(self, name)))
        if self.occurred_at > self.known_at:
            raise ValueError("biết trước khi xảy ra (nhìn trước tương lai)")
        # "|" ngăn các phần của khóa: có trong subject thì hai sự kiện khác nhau có thể trùng khóa.
        for v, limit in ((self.subject, MAX_SUBJECT), (self.version, MAX_VERSION)):
            if not v or len(v) > limit or "|" in v:
                raise ValueError("subject / version không hợp lệ")

    @property
    def event_id(self) -> str:
        """Tất định: cùng dữ liệu → cùng khóa, quét lại hay chạy lại không sinh thêm."""
        raw = f"{self.event_type.value}|{self.subject}|{self.version}"
        return hashlib.sha256(raw.encode()).hexdigest()[:40]

    @property
    def order_key(self) -> tuple[datetime, str, str, str]:
        """Thứ tự toàn phần theo lúc biết; không phụ thuộc thứ tự ghi."""
        return self.known_at, self.event_type.value, self.subject, self.version
