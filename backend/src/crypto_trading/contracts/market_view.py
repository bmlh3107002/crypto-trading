"""Nhận định thị trường của một cặp tại một lúc (MKV-01). Thiết kế:
``docs/thiet-ke/10-nhan-dinh-thi-truong.md``.

**Không nêu hướng nên đặt lệnh** (DEC-31): không có trường mua / bán, xác suất hay độ tin cậy.
``data_quality`` chỉ nói dữ liệu đầu vào. ``usable`` sai → không được dùng để ra lệnh mới.

Ý tưởng: gold_trading@72b7dd2 ``contracts/market_view.py``. Khác: không có ``bias``, ``p_up``,
``confidence``; nhận định không dùng được cũng là một giá trị, có lý do.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from crypto_trading.common.enums import SourceStatus
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Symbol


class ViewInput(Contract):
    """Một bản phân tích đã xét, đủ để tìm lại trong ``job_log``."""
    analyst: str
    version: str
    #: Trạng thái **tại lúc nhận định**: kết quả tốt nhưng đã hết hạn là ``STALE``.
    status: SourceStatus
    job_id: str | None = None  # None = chưa có kết quả nào
    as_of: UtcDatetime | None = None
    expires_at: UtcDatetime | None = None


class MarketState(Contract):
    """Giá **vừa qua** thế nào. Đo 2 năm: không số nào ở đây báo trước được hướng giá."""
    bar_close: UtcDatetime
    regime: Literal["TREND", "RANGE", "HIGH_VOL"]
    #: Chiều giá vừa đi; chỉ có khi ``TREND``, ``None`` = chưa rõ.
    recent_direction: Literal["UP", "DOWN"] | None
    near_threshold: bool
    h1_trend: Literal["UP", "DOWN", "FLAT"]
    #: Xu hướng H1 so với H4, D1.
    higher_timeframes: Literal["ALIGNED", "PARTIAL", "AGAINST", "UNKNOWN", "NO_TREND"]


class MarketView(Contract):
    #: Cùng cặp, cùng đầu vào, cùng trạng thái đầu vào → cùng mã, dù hỏi lúc nào.
    view_id: str
    version: str
    symbol: Symbol
    computed_at: UtcDatetime
    #: Hết hạn cùng đầu vào hết hạn sớm nhất. ``None`` khi không dùng được.
    expires_at: UtcDatetime | None
    usable: bool
    #: Vì sao không dùng được; rỗng khi dùng được.
    reasons: tuple[str, ...]
    data_quality: Annotated[float, Field(ge=0, le=1)]
    state: MarketState | None
    risk_flags: tuple[str, ...]
    quality_flags: tuple[str, ...]
    inputs: tuple[ViewInput, ...]

    @model_validator(mode="after")
    def _check(self) -> MarketView:
        if self.usable == bool(self.reasons):
            raise ValueError("không dùng được thì phải có lý do, dùng được thì không")
        if {self.usable} != {self.state is not None, self.expires_at is not None,
                             self.data_quality > 0}:
            raise ValueError("chỉ nhận định dùng được mới có mô tả, hạn và chất lượng dữ liệu")
        if not self.usable and (self.risk_flags or self.quality_flags):
            # Danh sách rủi ro lúc thiếu dữ liệu là danh sách thiếu: dễ hiểu nhầm thành ít rủi ro.
            raise ValueError("nhận định không dùng được thì không mang cờ")
        if self.expires_at is not None and self.expires_at <= self.computed_at:
            raise ValueError("expires_at phải sau computed_at")
        return self

    def usable_at(self, now: UtcDatetime) -> bool:
        return self.expires_at is not None and self.computed_at <= now < self.expires_at
