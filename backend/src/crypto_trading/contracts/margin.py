"""Bậc ký quỹ duy trì của Binance cho một cặp (RSK-01).

Ký quỹ duy trì = giá trị vị thế × ``mmr`` − ``cum`` của bậc chứa giá trị đó. ``cum`` được sàn đặt
sao cho số này **liền mạch** qua ranh giới giữa hai bậc; kiểm luôn điều đó để bắt số chép sai.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Price, Quantity, Symbol


class MarginBracket(Contract):
    """``floor <= giá trị vị thế < cap`` (USDT)."""

    floor: Quantity
    cap: Price
    max_leverage: Annotated[int, Field(ge=1)]
    mmr: Annotated[Decimal, Field(gt=0, lt=1)]
    cum: Quantity


class MarginTable(Contract):
    symbol: Symbol
    #: ``BINANCE_WEB`` = chép tay từ trang công khai, chỉ dùng cho giả lập. Gửi lệnh thật (GĐ9) phải
    #: đọc ``BINANCE_API`` bằng khóa của chính tài khoản.
    source: Literal["BINANCE_WEB", "BINANCE_API"]
    read_on: date
    brackets: Annotated[tuple[MarginBracket, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self) -> MarginTable:
        first = self.brackets[0]
        if first.floor or first.cum:
            raise ValueError("bậc đầu phải bắt đầu từ 0")
        for b in self.brackets:
            if b.cap <= b.floor:
                raise ValueError("bậc rỗng")
        for a, b in zip(self.brackets, self.brackets[1:], strict=False):
            if b.floor != a.cap or b.mmr <= a.mmr or b.max_leverage >= a.max_leverage:
                raise ValueError("các bậc không nối tiếp nhau")
            if b.cum != a.cum + b.floor * (b.mmr - a.mmr):
                raise ValueError("cum không liền mạch: số chép sai hoặc sàn đổi cách tính")
        return self

    @property
    def top(self) -> Decimal:
        return self.brackets[-1].cap

    def at(self, notional: Decimal) -> MarginBracket | None:
        """Bậc chứa giá trị vị thế này; ``None`` = ngoài bảng."""
        return next((b for b in self.brackets if b.floor <= notional < b.cap), None)
