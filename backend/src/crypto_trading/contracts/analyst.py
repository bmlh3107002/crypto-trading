"""Kết quả chung của mọi bản phân tích (ANA-01). Lưu nguyên dạng JSON trong ``job_log.result``.

``data_quality`` chỉ nói **dữ liệu đầu vào** tốt tới đâu (0 = không dùng được, 1 = đủ và sạch),
**không phải** xác suất hay độ tin cậy của dự báo.

Ý tưởng: gold_trading@72b7dd2 ``contracts/analyst.py``. Khác: đổi tên ``confidence`` để không bị
hiểu nhầm; dữ liệu hỏng thì contract **cấm** mang theo đặc trưng.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from pydantic import Field, model_validator

from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Symbol


class AnalystOutput(Contract):
    analyst: str
    version: str
    symbol: Symbol | None = None  # None = chung cho mọi cặp
    timeframe: Timeframe | None = None
    #: Kết quả mô tả thị trường tới lúc này (nến: giờ đóng của nến cuối).
    as_of: UtcDatetime
    computed_at: UtcDatetime
    expires_at: UtcDatetime
    status: SourceStatus
    data_quality: Annotated[float, Field(ge=0, le=1)]
    features: dict[str, Any] = {}
    #: Mã ngắn giải thích kết quả, hoặc lý do không dùng được.
    drivers: tuple[str, ...] = ()
    risk_flags: tuple[str, ...] = ()
    quality_flags: tuple[str, ...] = ()
    #: Đầu vào đã dùng, đủ để truy lại và tính lại.
    input: dict[str, Any] = {}

    @model_validator(mode="after")
    def _check(self) -> AnalystOutput:
        if not self.as_of <= self.computed_at:
            raise ValueError("as_of sau lúc tính (nhìn trước tương lai)")
        if self.expires_at <= self.as_of:
            raise ValueError("expires_at phải sau as_of")
        usable = self.status is SourceStatus.HEALTHY
        if usable != (self.data_quality > 0) or usable != bool(self.features):
            raise ValueError("chỉ dữ liệu HEALTHY mới có đặc trưng và data_quality > 0")
        # Pydantic lặng lẽ đổi NaN / vô cực trong dict thành null khi xuất JSON → chặn từ đây.
        json.dumps([self.features, self.input], allow_nan=False)
        return self

    def usable_at(self, now: UtcDatetime) -> bool:
        return self.status is SourceStatus.HEALTHY and self.computed_at <= now < self.expires_at

    def status_at(self, now: UtcDatetime) -> SourceStatus:
        """Kết quả tốt nhưng ngoài hạn là ``STALE``."""
        if self.status is SourceStatus.HEALTHY and not self.usable_at(now):
            return SourceStatus.STALE
        return self.status
