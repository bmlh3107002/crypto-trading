"""Hồ sơ rủi ro người dùng đặt (RPF-01). Mỗi lần lưu là một phiên bản mới; hiện tại = bản cuối.

Chưa có bản nào = **chưa được duyệt lệnh nào**, không có số mặc định thay thế.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import Field, StrictInt

from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.records import Actor
from crypto_trading.risk import policy
from crypto_trading.risk.policy import MAX_LEVERAGE, MAX_RISK_PERCENT


class RiskSettings(Contract):
    #: Vốn **giả lập** (USDT), chỉ cho PAPER. Testnet và lệnh thật đọc số dư của sàn (GĐ9).
    paper_capital: Annotated[Decimal, Field(gt=0, le=10_000_000, decimal_places=2)]
    #: Phần trăm vốn được phép lỗ mỗi lệnh. Chỉ hạ được, không vượt DEC-05.
    risk_percent: Annotated[Decimal, Field(gt=0, le=MAX_RISK_PERCENT, decimal_places=2)]
    #: Mức trần; lệnh có SL rộng tự dùng thấp hơn (DEC-34).
    max_leverage: Annotated[StrictInt, Field(ge=1, le=MAX_LEVERAGE)]

    @property
    def risk_budget(self) -> Decimal:
        """Số USDT được phép lỗ mỗi lệnh khi giả lập."""
        return self.paper_capital * self.risk_percent / 100

    # Ba mức cứng (DEC-05, DEC-36): người dùng không đổi được. Bot tiền giả có hồ sơ riêng
    # (``demo_profile``), dùng chung cách tính với hồ sơ này.

    @property
    def open_risk_percent(self) -> Decimal:
        return policy.MAX_OPEN_RISK_PERCENT

    @property
    def daily_loss_percent(self) -> Decimal:
        return policy.DAILY_LOSS_PERCENT

    @property
    def weekly_loss_percent(self) -> Decimal:
        return policy.WEEKLY_LOSS_PERCENT


class RiskProfile(RiskSettings):
    version: Annotated[StrictInt, Field(ge=1)]
    at: UtcDatetime
    actor: Actor
