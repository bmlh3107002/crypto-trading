"""Khối lượng và đòn bẩy của một lệnh từ số tiền được phép lỗ (RSK-02, RSK-03).

Lỗ khi chạm SL tính **đủ**: khoảng giá, trượt giá hai đầu, phí hai đầu, funding dự phòng (DEC-05).
Đòn bẩy **không** quyết định mức lỗ này; nó chỉ quyết định ký quỹ và giá thanh lý.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field

from crypto_trading.common.enums import Side
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Price, Quantity, Symbol
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk.liquidation import OutOfTable, liquidation_price

#: DEC-35: khoảng cách tới giá thanh lý ít nhất bằng 1,5 lần khoảng cách tới SL.
LIQUIDATION_BUFFER = Decimal("1.5")
Rate = Annotated[Decimal, Field(ge=0, lt=Decimal("0.05"))]


class Costs(Contract):
    """Tỉ lệ trên giá trị lệnh. Không có mặc định: bên gọi phải nói rõ dùng số nào."""

    taker_fee: Rate
    entry_slippage: Rate
    stop_slippage: Rate
    #: Tổng funding phải trả trong suốt thời gian giữ, trường hợp xấu. Không bao giờ tính phần được
    #: nhận.
    funding: Rate

    def worst_entry(self, side: Side, entry: Decimal) -> Decimal:
        return entry * (1 + side.sign * self.entry_slippage)

    def loss_per_unit(self, side: Side, entry: Decimal, stop: Decimal) -> Decimal:
        """Lỗ của 1 coin khi SL khớp, mọi thứ đều bất lợi."""
        a, b = self.worst_entry(side, entry), stop * (1 - side.sign * self.stop_slippage)
        return side.sign * (a - b) + self.taker_fee * (a + b) + self.funding * max(a, b)


@unique
class Refusal(StrEnum):
    SYMBOL_BLOCKED = "SYMBOL_BLOCKED"  # sàn không cho giao dịch cặp này
    FILTERS_CONFLICT = "FILTERS_CONFLICT"  # hai bước khối lượng của sàn không chia hết cho nhau
    STOP_WRONG_SIDE = "STOP_WRONG_SIDE"
    STOP_OFF_TICK = "STOP_OFF_TICK"
    PRICE_OUT_OF_RANGE = "PRICE_OUT_OF_RANGE"
    BUDGET_TOO_SMALL = "BUDGET_TOO_SMALL"  # lệnh nhỏ nhất của sàn vẫn lỗ quá mức cho phép
    ORDER_TOO_LARGE = "ORDER_TOO_LARGE"  # vượt bảng bậc ký quỹ
    STOP_TOO_FAR = "STOP_TOO_FAR"  # x1 vẫn không đủ khoảng đệm tới giá thanh lý
    MARGIN_TOO_SMALL = "MARGIN_TOO_SMALL"


class Refused(Contract):
    reason: Refusal
    #: Số USDT tối thiểu cần có để hết lý do này: mức được phép lỗ (``BUDGET_TOO_SMALL``) hoặc số dư
    #: còn trống (``MARGIN_TOO_SMALL``).
    need: Decimal | None = None


class SizedOrder(Contract):
    symbol: Symbol
    side: Side
    qty: Price
    entry: Price
    stop: Price
    leverage: Annotated[int, Field(ge=1)]
    #: Mọi số tiền dưới đây tính ở giá vào xấu nhất.
    notional: Price
    margin: Price
    #: Giá mark, đã trừ funding dự phòng khỏi ký quỹ. ``None`` = không thể bị thanh lý.
    liquidation: Price | None
    #: Lỗ khi SL khớp, đã gồm phí, trượt giá, funding dự phòng. Trượt quá mức dự phòng thì lỗ hơn.
    loss_at_stop: Quantity


def stop_on_tick(side: Side, stop: Decimal, tick: Decimal) -> Decimal:
    """SL về đúng bước giá của sàn, làm tròn **về phía giá vào** nên không bao giờ lỗ thêm. Không
    dùng ``quantize``: bước giá BTC là ``0.10``, ``quantize`` hiểu thành hai số lẻ và cho ra giá sàn
    từ chối."""
    up = side is Side.LONG
    return (stop / tick).to_integral_value(ROUND_CEILING if up else ROUND_FLOOR) * tick


def size_order(*, side: Side, entry: Decimal, stop: Decimal, risk_budget: Decimal,
               available: Decimal, max_leverage: int, costs: Costs, rules: SymbolRules,
               table: MarginTable) -> SizedOrder | Refused:
    """``risk_budget``: số USDT được phép lỗ. ``available``: số dư còn trống để ký quỹ."""
    if not all(isinstance(x, Decimal) for x in (entry, stop, risk_budget, available)):
        raise TypeError("giá và tiền phải là Decimal")
    if rules.symbol != table.symbol:
        raise ValueError("bộ lọc và bậc ký quỹ không cùng một cặp")
    if max_leverage < 1:
        raise ValueError("đòn bẩy phải từ 1")
    if rules.problem:
        return Refused(reason=Refusal.SYMBOL_BLOCKED)
    if not all(rules.min_price <= p <= rules.max_price for p in (entry, stop)):
        return Refused(reason=Refusal.PRICE_OUT_OF_RANGE)
    if side.sign * (entry - stop) <= 0:
        return Refused(reason=Refusal.STOP_WRONG_SIDE)
    if stop % rules.tick_size:
        return Refused(reason=Refusal.STOP_OFF_TICK)

    # Lệnh MARKET phải qua cả LOT_SIZE lẫn MARKET_LOT_SIZE: lấy cái chặt hơn.
    fine, step = sorted((rules.step_size, rules.market_step_size))
    if step % fine:
        return Refused(reason=Refusal.FILTERS_CONFLICT)
    unit, price = costs.loss_per_unit(side, entry, stop), costs.worst_entry(side, entry)
    qty = min(risk_budget / unit, rules.max_qty, rules.market_max_qty)
    qty = (qty / step).to_integral_value(ROUND_FLOOR) * step
    # Sàn xét giá trị tối thiểu theo giá lúc nhận lệnh, có thể thấp hơn giá đang xét một chút.
    least = max(rules.min_qty, rules.market_min_qty,
                rules.min_notional / (entry * (1 - costs.entry_slippage)))
    least = (least / step).to_integral_value(ROUND_CEILING) * step
    if qty < least:
        return Refused(reason=Refusal.BUDGET_TOO_SMALL, need=least * unit)

    notional = qty * price
    bracket = table.at(notional)
    if bracket is None:
        return Refused(reason=Refusal.ORDER_TOO_LARGE)
    wanted = LIQUIDATION_BUFFER * side.sign * (price - stop)
    # DEC-34: đòn bẩy cao nhất còn đủ khoảng đệm; không bao giờ vượt mức người dùng đặt.
    for leverage in range(min(max_leverage, bracket.max_leverage), 0, -1):
        margin = notional / leverage
        left = margin - costs.funding * notional  # funding trừ thẳng vào ký quỹ isolated
        if left <= 0:
            continue
        try:
            liq = liquidation_price(side, qty, price, left, table)
        except OutOfTable:
            return Refused(reason=Refusal.ORDER_TOO_LARGE)
        if liq is None or side.sign * (price - liq) >= wanted:
            break
    else:
        return Refused(reason=Refusal.STOP_TOO_FAR)
    need = margin + costs.taker_fee * notional
    if need > available:
        return Refused(reason=Refusal.MARGIN_TOO_SMALL, need=need)
    return SizedOrder(symbol=rules.symbol, side=side, qty=qty, entry=entry, stop=stop,
                      leverage=leverage, notional=notional, margin=margin, liquidation=liq,
                      loss_at_stop=qty * unit)
