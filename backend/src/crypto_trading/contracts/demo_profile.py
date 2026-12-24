"""Hồ sơ của bot tự đánh **tiền giả** trên sàn demo (EXE-04, DEC-81): năm số người dùng tự nhập,
không chặn ở mức của tiền thật. Mỗi lần lưu là một phiên bản mới.

Cùng tên trường và cùng các mức với ``RiskSettings`` để sổ rủi ro và cổng duyệt dùng chung một cách
tính. Không có đường nào đưa hồ sơ này sang lệnh tiền thật.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import Field, StrictInt

from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.records import Actor

Percent = Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)]


class DemoSettings(Contract):
    #: Vốn để tính cỡ lệnh (USDT), không phải số dư ví demo.
    paper_capital: Annotated[Decimal, Field(gt=0, le=10_000_000, decimal_places=2)]
    risk_percent: Percent
    #: Mức trần; lệnh có SL rộng tự dùng thấp hơn (DEC-34, DEC-35).
    max_leverage: Annotated[StrictInt, Field(ge=1, le=125)]
    daily_loss_percent: Percent
    weekly_loss_percent: Percent

    @property
    def open_risk_percent(self) -> Decimal:
        """Một lệnh một lúc (DEC-42) nên tổng các lệnh đang mở bằng mức mỗi lệnh."""
        return self.risk_percent


class DemoProfile(DemoSettings):
    version: Annotated[StrictInt, Field(ge=1)]
    at: UtcDatetime
    actor: Actor
