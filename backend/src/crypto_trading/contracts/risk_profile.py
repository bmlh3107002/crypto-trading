"""Năm số người dùng đặt cho **lệnh tự đánh bằng tiền thật** (RPF-01, DEC-87). Mỗi lần lưu là một
phiên bản mới; hiện tại = bản cuối. Chưa có bản nào thì không có số mặc định thay thế.

Bot không khóa được tài khoản của người dùng, nên các số này không bị chặn ở mức nào: chỉ dùng để
tính lệnh và để cảnh báo. Phần **tự động** chỉ được đọc qua ``capped()``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import Field, StrictInt

from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.records import Actor
from crypto_trading.risk import policy

Percent = Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)]


class FiveNumbers(Contract):
    """Dùng chung cho tiền thật và tiền giả (``demo_profile``): cùng ý nghĩa, cùng cách tính."""
    #: Vốn để tính cỡ lệnh (USDT), không phải số dư ví.
    paper_capital: Annotated[Decimal, Field(gt=0, le=10_000_000, decimal_places=2)]
    #: Phần trăm vốn được phép lỗ mỗi lệnh.
    risk_percent: Percent
    #: Mức trần; lệnh có SL rộng tự dùng thấp hơn (DEC-34, DEC-35).
    max_leverage: Annotated[StrictInt, Field(ge=1, le=125)]
    daily_loss_percent: Percent
    weekly_loss_percent: Percent

    @property
    def open_risk_percent(self) -> Decimal:
        """Tổng các lệnh đang mở được lỗ tối đa bằng mức của một lệnh."""
        return self.risk_percent

    @property
    def risk_budget(self) -> Decimal:
        """Số USDT được phép lỗ mỗi lệnh."""
        return self.paper_capital * self.risk_percent / 100


class RiskSettings(FiveNumbers):
    pass


class RiskProfile(RiskSettings):
    version: Annotated[StrictInt, Field(ge=1)]
    at: UtcDatetime
    actor: Actor

    def capped(self) -> CappedProfile:
        """Bản cho phần tự động: số nào cao hơn luật cứng (DEC-04, DEC-05) thì hạ xuống đúng luật,
        số thấp hơn thì giữ."""
        return CappedProfile(**self.model_dump() | {
            "risk_percent": min(self.risk_percent, policy.MAX_RISK_PERCENT),
            "max_leverage": min(self.max_leverage, policy.MAX_LEVERAGE),
            "daily_loss_percent": min(self.daily_loss_percent, policy.DAILY_LOSS_PERCENT),
            "weekly_loss_percent": min(self.weekly_loss_percent, policy.WEEKLY_LOSS_PERCENT)})


class CappedProfile(RiskProfile):
    """Số mà phần tự động được dùng: không bao giờ vượt ``risk.policy``."""

    @property
    def open_risk_percent(self) -> Decimal:
        return policy.MAX_OPEN_RISK_PERCENT  # DEC-36
