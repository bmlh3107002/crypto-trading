"""Hồ sơ của bot tự đánh **tiền giả** trên sàn demo (EXE-04, DEC-81): năm số người dùng tự nhập,
không chặn ở mức của tiền thật. Mỗi lần lưu là một phiên bản mới.

Không có đường nào đưa hồ sơ này sang lệnh tiền thật.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StrictInt

from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.records import Actor
from crypto_trading.contracts.risk_profile import FiveNumbers


class DemoSettings(FiveNumbers):
    pass


class DemoProfile(DemoSettings):
    version: Annotated[StrictInt, Field(ge=1)]
    at: UtcDatetime
    actor: Actor
