"""Giá thanh lý, ký quỹ isolated, chế độ một chiều (RSK-01).

Công thức: https://www.binance.com/en/support/faq/detail/b3c689c1f50a44cabb3a84e663b81d93 (đọc
2026-12-23), phần isolated: ``TMM = UPNL = 0``, ``WB`` = ký quỹ của riêng vị thế. Đây là giá
**mark**, không phải giá khớp gần nhất.
"""

from __future__ import annotations

from decimal import Decimal

from crypto_trading.common.enums import Side
from crypto_trading.contracts.margin import MarginTable


class OutOfTable(ValueError):
    """Giá trị vị thế vượt bảng bậc ký quỹ → không tính được, không đoán."""


def root(side: Side, qty: Decimal, entry: Decimal, margin: Decimal, mmr: Decimal,
         cum: Decimal) -> Decimal:
    """Giá mà ký quỹ + lãi lỗ = ký quỹ duy trì, nếu vị thế nằm trong đúng một bậc."""
    s = side.sign
    return (margin + cum - s * qty * entry) / (qty * (mmr - s))


def liquidation_price(side: Side, qty: Decimal, entry: Decimal, margin: Decimal,
                      table: MarginTable) -> Decimal | None:
    """``None`` = không giá dương nào làm vị thế bị thanh lý (chỉ có ở mua với đòn bẩy x1).

    Giá đi thì giá trị vị thế đổi, có thể sang bậc khác bậc lúc vào. Ký quỹ duy trì là **số lớn
    nhất** trong các đường thẳng của mọi bậc (``mmr`` tăng dần, ``cum`` liền mạch), nên giá thanh lý
    là giá **gặp trước tiên**: cao nhất nếu mua, thấp nhất nếu bán.
    """
    if qty <= 0 or entry <= 0 or margin <= 0:
        raise ValueError("khối lượng, giá vào, ký quỹ phải dương")
    found = [root(side, qty, entry, margin, b.mmr, b.cum) for b in table.brackets]
    price = max(found) if side is Side.LONG else min(found)
    if qty * max(price, entry) >= table.top:
        raise OutOfTable(table.symbol)
    return price if price > 0 else None
