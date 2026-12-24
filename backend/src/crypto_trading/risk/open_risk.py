"""Các lệnh đang mở trên tài khoản người dùng có thể lỗ bao nhiêu (MAN-04, DEC-36 cho lệnh tự đánh).

Tính theo SL **đang có trên sàn**, không theo dự định: SL qua giá vào thì phần đó về 0, nới SL thì
tăng. Phần không có SL: ký quỹ riêng thì coi như mất hết ký quỹ, ký quỹ chung thì mất hết số dư ví.

Chỉ để cảnh báo. Lỗ kể từ giá vào, thêm phí và trượt giá lúc thoát; phí vào và funding đã trả thì
sàn đã trừ khỏi số dư rồi.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from crypto_trading.contracts.account import AccountPosition, AccountSnapshot, Protection
from crypto_trading.risk.sizing import LIQUIDATION_BUFFER, Costs

ZERO = Decimal(0)


def position_loss(p: AccountPosition, wallet: Decimal, costs: Costs) -> Decimal | None:
    """USDT mất nếu giá đi ngược tới cùng. ``None``: ký quỹ không phải USDT, không quy đổi."""
    if p.margin_asset != "USDT":
        return None
    sign, left, loss = p.side.sign, p.qty, ZERO
    # Giá đi ngược thì chạm SL gần nhất trước: mua là SL cao nhất, bán là SL thấp nhất.
    for e in sorted((e for e in p.exits if e.counted), key=lambda e: -sign * e.trigger):
        qty = left if e.closes_all else min(left, e.qty)
        out = e.trigger * (1 - sign * costs.stop_slippage)
        loss += qty * max(sign * (p.entry - out) + costs.taker_fee * out, ZERO)
        left -= qty
    if p.isolated:
        return min(loss + p.margin * left / p.qty, p.margin)
    return max(loss, wallet) if left > 0 else loss


def stop_and_liquidation(p: AccountPosition) -> tuple[Decimal, Decimal] | None:
    """Khoảng cách từ giá vào tới SL xa nhất và tới giá thanh lý (âm = phía có lãi). ``None``: thiếu
    một trong hai."""
    sign = p.side.sign
    far = [sign * (p.entry - e.trigger) for e in p.exits if e.counted]
    if p.liquidation is None or not far:
        return None
    return max(far), sign * (p.entry - p.liquidation)


def liquidation_too_close(stop: Decimal, liquidation: Decimal) -> bool:
    """DEC-35: giá thanh lý phải xa hơn SL ít nhất ``LIQUIDATION_BUFFER`` lần."""
    return stop > 0 and 0 < liquidation < LIQUIDATION_BUFFER * stop


@dataclass(frozen=True)
class OpenRisk:
    #: Tổng của các lệnh tính được, không quá số dư ví.
    total: Decimal
    #: Phần của các lệnh có đủ SL.
    protected: Decimal
    parts: tuple[tuple[AccountPosition, Decimal], ...]
    #: Có lệnh không tính được → ``total`` là mức **ít nhất**.
    partial: bool


def open_risk(a: AccountSnapshot, costs: Costs) -> OpenRisk:
    found = [(p, position_loss(p, a.wallet, costs)) for p in a.positions]
    parts = tuple((p, x) for p, x in found if x is not None)
    total = sum((x for _, x in parts), ZERO)
    return OpenRisk(
        total=min(total, max(a.wallet, ZERO)), partial=len(parts) < len(found), parts=parts,
        protected=sum((x for p, x in parts if p.protection is Protection.FULL), ZERO))
