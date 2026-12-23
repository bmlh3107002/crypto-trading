"""Sổ rủi ro (LED-01, LED-02): từng dòng sổ và mức còn được lỗ tính ra từ sổ.

Tiền tính bằng USDT. ``pnl`` luôn là số **ròng**: đã trừ phí hai đầu, trượt giá và funding.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field, model_validator

from crypto_trading.common.enums import Side
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Quantity, Symbol
from crypto_trading.contracts.records import ReasonCode

#: Mã tất định của lệnh (vd. ``proposal_id``): làm lại sau khi máy sập vẫn ra đúng mã đó.
TradeId = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
#: Khớp cột ``Numeric(20, 8)``: quá số lẻ hay quá lớn thì từ chối, không để DB tự làm tròn.
Usdt = Annotated[Decimal, Field(max_digits=20, decimal_places=8)]


@unique
class LedgerKind(StrEnum):
    RESERVE = "RESERVE"  # giữ chỗ trước khi gửi lệnh
    RELEASE = "RELEASE"  # lệnh chưa từng khớp: trả chỗ, không lãi không lỗ
    CLOSE = "CLOSE"  # vị thế đã đóng hết: trả chỗ và ghi lãi lỗ
    #: DEC-63: bỏ một lệnh vì phần còn được lỗ của ngày / tuần không đủ cho lệnh nhỏ nhất. Tính như
    #: đã chạm mức.
    STOP = "STOP"


class LedgerEvent(Contract):
    trade_id: TradeId
    kind: LedgerKind
    at: UtcDatetime
    symbol: Symbol
    side: Side
    #: Số tiền lệnh này có thể lỗ khi chạm SL; dòng trả chỗ chép lại từ dòng giữ chỗ. ``STOP``: mức
    #: lỗ của lệnh nhỏ nhất đã không đủ chỗ.
    risk: Annotated[Usdt, Field(gt=0)]
    pnl: Usdt | None = None
    #: Dòng này làm ngày / tuần chạm mức lỗ tối đa.
    day_stop: bool = False
    week_stop: bool = False
    #: Hồ sơ rủi ro dùng để cho giữ chỗ.
    profile_version: Annotated[int, Field(ge=1)] | None = None
    reason: ReasonCode | None = None

    @model_validator(mode="after")
    def _check(self) -> LedgerEvent:
        k = self.kind
        if ((self.pnl is not None) != (k is LedgerKind.CLOSE)
                or (self.profile_version is not None) != (k is LedgerKind.RESERVE)
                or (self.reason is not None) != (k is LedgerKind.RELEASE)):
            raise ValueError("lãi lỗ chỉ ở CLOSE, hồ sơ chỉ ở RESERVE, lý do chỉ ở RELEASE")
        stops = self.day_stop or self.week_stop
        if stops and k is not LedgerKind.STOP and not (self.pnl is not None and self.pnl < 0):
            raise ValueError("chỉ một lần đóng lỗ mới làm chạm mức lỗ")
        if k is LedgerKind.STOP and not stops:
            raise ValueError("dòng STOP phải nói chạm mức ngày hay tuần")
        return self


@unique
class Cap(StrEnum):
    """Mức nào đang quyết định cỡ lệnh tới."""
    PER_TRADE = "PER_TRADE"
    OPEN = "OPEN"
    DAY = "DAY"
    WEEK = "WEEK"


class LossLock(Contract):
    """Đã chạm mức lỗ của ngày hoặc tuần: không có lệnh mới, không mở lại được trước ``until``."""
    by: Cap
    until: UtcDatetime
    #: Chưa lỗ tới đúng mức, nhưng phần còn lại không đủ cho lệnh nhỏ nhất của sàn (DEC-63).
    no_room: bool = False


class Period(Contract):
    """Ngày hoặc tuần hiện tại. Ngày bắt đầu 00:00 UTC, tuần bắt đầu thứ Hai (DEC-58)."""
    start: UtcDatetime
    until: UtcDatetime
    #: Vốn lúc đầu kỳ, gốc để tính ``limit``.
    base: Decimal
    limit: Quantity
    #: Lãi lỗ đã chốt trong kỳ.
    pnl: Decimal
    #: Lệnh mới còn được lỗ chừng này trong kỳ, đã trừ phần các lệnh đang mở có thể lỗ.
    left: Quantity


class RiskBudget(Contract):
    at: UtcDatetime
    #: Vốn người dùng nhập, và lãi lỗ đã chốt từ đầu tới giờ. Vốn hiện tại là tổng hai số.
    capital: Decimal
    realized: Decimal
    equity: Decimal
    per_trade: Quantity
    #: Các lệnh đang mở có thể lỗ tổng cộng bao nhiêu, và còn chỗ bao nhiêu (DEC-36).
    held: Quantity
    open_left: Quantity
    day: Period
    week: Period
    #: Lệnh tới được lỗ tối đa chừng này; 0 = không được vào lệnh.
    allowed: Quantity
    limited_by: Cap
    lock: LossLock | None


class LedgerTrade(Contract):
    """Một lệnh trong sổ, gộp dòng giữ chỗ với dòng trả chỗ (nếu đã có)."""
    trade_id: TradeId
    symbol: Symbol
    side: Side
    risk: Usdt
    opened_at: UtcDatetime
    ended_at: UtcDatetime | None = None
    #: ``None`` khi còn mở hoặc khi lệnh chưa từng khớp.
    pnl: Usdt | None = None
    released: ReasonCode | None = None
