"""Một ô của bảng lịch lãi lỗ."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import Field

from crypto_trading.contracts.base import Contract


class PnlDay(Contract):
    """Ngày bắt đầu 00:00 UTC, tức 7 giờ sáng giờ Việt Nam (DEC-58). Ngày trống thì không có ô."""
    day: date
    #: USDT, sau phí và funding.
    result: Decimal
    #: Số lệnh đóng trong ngày; ``None`` = chưa rõ, còn thiếu lần khớp của ngày này.
    closed: Annotated[int, Field(ge=0)] | None
    #: Có khoản chưa biết hoặc chưa quy ra USDT được, nên ``result`` còn thiếu.
    partial: bool = False
