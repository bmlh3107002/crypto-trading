"""Tính thử một lệnh do người dùng tự nhập (RPF-03). Chỉ để xem: không lưu, không duyệt, không gửi.

Khác ``size_order`` của bot ở ba điểm:

- Giá vào là giá người dùng coi như **đã khớp**, nên không cộng trượt giá lúc vào.
- Đòn bẩy giữ đúng số đã nhập, không tự hạ.
- Vượt luật của bot (DEC-04, DEC-05, DEC-35) vẫn tính, kèm cảnh báo. Luật của bot không đổi.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field, StrictInt, model_validator

from crypto_trading.common.enums import Side
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Price, Quantity, Symbol
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk.liquidation import OutOfTable, liquidation_price
from crypto_trading.risk.policy import MAX_LEVERAGE, MAX_RISK_PERCENT
from crypto_trading.risk.sizing import LIQUIDATION_BUFFER, Costs, stop_on_tick

Typed = Annotated[Decimal, Field(gt=0, le=1_000_000_000, decimal_places=8)]


class TradeIdea(Contract):
    symbol: Symbol
    side: Side
    entry: Typed
    leverage: Annotated[StrictInt, Field(ge=1, le=1000)]
    stop: Typed | None = None
    target: Typed | None = None
    capital: Typed | None = None
    #: Đúng một trong hai: ``margin`` = ký quỹ tự bỏ ra; ``risk_percent`` = phần trăm vốn chịu lỗ
    #: khi chạm SL (cần ``capital`` và ``stop``).
    margin: Typed | None = None
    risk_percent: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)] | None = None

    @model_validator(mode="after")
    def _one_way_to_size(self) -> TradeIdea:
        if (self.margin is None) == (self.risk_percent is None):
            raise ValueError("cần đúng một trong hai: ký quỹ hoặc phần trăm rủi ro")
        if self.risk_percent is not None and (self.capital is None or self.stop is None):
            raise ValueError("tính theo rủi ro thì cần vốn và SL")
        return self


@unique
class CalcRefusal(StrEnum):
    SYMBOL_BLOCKED = "SYMBOL_BLOCKED"
    FILTERS_CONFLICT = "FILTERS_CONFLICT"
    PRICE_OUT_OF_RANGE = "PRICE_OUT_OF_RANGE"
    STOP_WRONG_SIDE = "STOP_WRONG_SIDE"
    TARGET_WRONG_SIDE = "TARGET_WRONG_SIDE"
    ORDER_TOO_SMALL = "ORDER_TOO_SMALL"
    ORDER_TOO_LARGE = "ORDER_TOO_LARGE"
    LEVERAGE_TOO_HIGH = "LEVERAGE_TOO_HIGH"


class CalcRefused(Contract):
    reason: CalcRefusal
    #: ``ORDER_TOO_SMALL``: ký quỹ (hoặc vốn, nếu tính theo rủi ro) ít nhất, USDT.
    #: ``LEVERAGE_TOO_HIGH``: đòn bẩy cao nhất sàn cho với giá trị lệnh này.
    need: Decimal | None = None


@unique
class CalcWarning(StrEnum):
    LIQUIDATED_FIRST = "LIQUIDATED_FIRST"  # giá thanh lý tới trước (hoặc đúng) SL
    LIQUIDATION_NEAR = "LIQUIDATION_NEAR"  # chưa đủ 1,5 lần khoảng SL (DEC-35)
    NO_STOP = "NO_STOP"
    OVER_CAPITAL = "OVER_CAPITAL"  # ký quỹ + phí vào nhiều hơn vốn
    OVER_RISK = "OVER_RISK"  # quá 2 % vốn (DEC-05)
    OVER_LEVERAGE = "OVER_LEVERAGE"  # quá trần của bot (DEC-04)


class TradeMath(Contract):
    qty: Price
    notional: Price
    margin: Price
    entry_fee: Quantity
    #: Giá **mark**, công thức isolated của Binance với đủ ký quỹ. ``None`` = không thể bị thanh lý.
    liquidation: Price | None
    #: Khoảng cách từ giá vào, tỉ lệ 0..1.
    liquidation_distance: Quantity | None
    #: Như trên sau khi trả hết funding dự phòng.
    liquidation_after_funding: Price | None
    #: Giá đóng để vừa đủ trả phí hai đầu.
    breakeven: Price
    breakeven_after_funding: Price
    #: Gồm phí hai đầu, trượt giá lúc đóng, funding dự phòng. ``None`` = không có SL, hoặc bị thanh
    #: lý trước khi tới SL.
    loss_at_stop: Quantity | None
    #: Isolated: mất hết ký quỹ và phí vào.
    loss_if_liquidated: Quantity
    #: Lỗ xấu nhất ở trên so với vốn, phần trăm. ``None`` = chưa nhập vốn.
    loss_percent: Quantity | None
    #: Cùng cách tính chi phí như lỗ. Âm = TP quá gần, không đủ trả phí.
    profit_at_target: Decimal | None
    reward_ratio: Decimal | None
    #: Đòn bẩy cao nhất bot được dùng với SL này; ``None`` = không có SL, hoặc x1 cũng không đủ xa.
    safe_leverage: int | None
    warnings: tuple[CalcWarning, ...]


def breakeven(side: Side, entry: Decimal, fee: Decimal, funding: Decimal) -> Decimal:
    """Giá đóng mà lãi vừa bằng phí taker hai đầu và funding (tính trên giá cao hơn trong hai giá,
    như ``Costs.loss_per_unit``)."""
    if side is Side.LONG:
        return entry * (1 + fee) / (1 - fee - funding)
    return entry * (1 - fee - funding) / (1 + fee)


def calculate(idea: TradeIdea, *, costs: Costs, rules: SymbolRules,
              table: MarginTable) -> TradeMath | CalcRefused:
    if not idea.symbol == rules.symbol == table.symbol:
        raise ValueError("lệnh, bộ lọc, bậc ký quỹ không cùng một cặp")
    side, entry, stop, target = idea.side, idea.entry, idea.stop, idea.target
    s, lev, tick = side.sign, idea.leverage, rules.tick_size
    costs = costs.model_copy(update={"entry_slippage": Decimal(0)})
    if rules.problem:
        return CalcRefused(reason=CalcRefusal.SYMBOL_BLOCKED)
    if not all(rules.min_price <= p <= rules.max_price for p in (entry, stop, target) if p):
        return CalcRefused(reason=CalcRefusal.PRICE_OUT_OF_RANGE)
    if stop is not None and s * (entry - stop) <= 0:
        return CalcRefused(reason=CalcRefusal.STOP_WRONG_SIDE)
    if target is not None and s * (target - entry) <= 0:
        return CalcRefused(reason=CalcRefusal.TARGET_WRONG_SIDE)

    fine, step = sorted((rules.step_size, rules.market_step_size))
    if step % fine:
        return CalcRefused(reason=CalcRefusal.FILTERS_CONFLICT)
    # Nhân trước, chia sau: ``50000 / 3`` không chia hết, chia trước thì hụt mất một bước.
    if idea.margin is not None:
        have, per, unit = idea.margin, Decimal(lev), entry
    else:
        have, per = idea.capital, idea.risk_percent
        unit = costs.loss_per_unit(side, entry, stop) * 100
    qty = (have * per / unit / step).to_integral_value(ROUND_FLOOR) * step
    least = max(rules.min_qty, rules.market_min_qty, rules.min_notional / entry)
    least = (least / step).to_integral_value(ROUND_CEILING) * step
    if qty < least:
        return CalcRefused(reason=CalcRefusal.ORDER_TOO_SMALL, need=least * unit / per)
    notional = qty * entry
    bracket = table.at(notional)
    if bracket is None or qty > min(rules.max_qty, rules.market_max_qty):
        return CalcRefused(reason=CalcRefusal.ORDER_TOO_LARGE)
    if lev > bracket.max_leverage:
        return CalcRefused(reason=CalcRefusal.LEVERAGE_TOO_HIGH, need=Decimal(bracket.max_leverage))

    def liquidation(leverage: int, funding: Decimal) -> Decimal | None:
        """Làm tròn về phía giá vào: con số hiện ra không bao giờ xa hơn thật."""
        p = liquidation_price(side, qty, entry, notional / leverage - funding * notional, table)
        return None if p is None else stop_on_tick(side, p, tick)

    def far_enough(leverage: int) -> bool:
        p = liquidation(leverage, costs.funding)
        return p is None or s * (entry - p) >= LIQUIDATION_BUFFER * s * (entry - stop)

    margin, fee = notional / lev, costs.taker_fee * notional
    warnings, loss, safe = [], None, None
    try:
        liq, liq_funding = liquidation(lev, Decimal(0)), liquidation(lev, costs.funding)
        if stop is not None:
            top = min(MAX_LEVERAGE, bracket.max_leverage)
            safe = next((x for x in range(top, 0, -1) if far_enough(x)), None)
            if liq is not None and s * (stop - liq) <= 0:
                warnings.append(CalcWarning.LIQUIDATED_FIRST)
            else:
                loss = qty * costs.loss_per_unit(side, entry, stop)
                if not far_enough(lev):
                    warnings.append(CalcWarning.LIQUIDATION_NEAR)
        else:
            warnings.append(CalcWarning.NO_STOP)
    except OutOfTable:
        return CalcRefused(reason=CalcRefusal.ORDER_TOO_LARGE)
    worst = margin + fee
    percent = (worst if loss is None else loss) * 100 / idea.capital if idea.capital else None
    if idea.capital and margin + fee > idea.capital:
        warnings.append(CalcWarning.OVER_CAPITAL)
    if percent is not None and percent > MAX_RISK_PERCENT:
        warnings.append(CalcWarning.OVER_RISK)
    if lev > MAX_LEVERAGE:
        warnings.append(CalcWarning.OVER_LEVERAGE)
    profit = None if target is None else -qty * costs.loss_per_unit(side, entry, target)
    return TradeMath(
        qty=qty, notional=notional, margin=margin, entry_fee=fee, liquidation=liq,
        liquidation_distance=None if liq is None else s * (entry - liq) / entry,
        liquidation_after_funding=liq_funding,
        breakeven=stop_on_tick(side, breakeven(side, entry, costs.taker_fee, Decimal(0)), tick),
        breakeven_after_funding=stop_on_tick(
            side, breakeven(side, entry, costs.taker_fee, costs.funding), tick),
        loss_at_stop=loss, loss_if_liquidated=worst, loss_percent=percent, profit_at_target=profit,
        reward_ratio=profit / loss if profit is not None and loss else None,
        safe_leverage=safe, warnings=tuple(warnings))
