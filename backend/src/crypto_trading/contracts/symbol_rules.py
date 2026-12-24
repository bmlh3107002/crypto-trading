"""Bộ lọc của sàn cho một cặp (ING-06), đọc từ ``exchangeInfo``.

Testnet và mainnet **khác nhau** (đo 2026-12-22, BTCUSDT: bước khối lượng 0,0001 / 0,001; giá lệnh
lệch tối đa ±5 % / ±3 %) → luôn dùng bộ lọc của sàn sẽ nhận lệnh. Làm tròn và sizing: GĐ5.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import Field, StringConstraints, model_validator

from crypto_trading.common.time import UtcDatetime, from_epoch_ms
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Symbol

Pos = Annotated[Decimal, Field(gt=0)]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Z_ ]{2,40}$")]
#: Loại lệnh bot bắt buộc phải có: vào / đóng (MARKET) và SL đặt trên sàn (STOP_MARKET).
REQUIRED_ORDER_TYPES = frozenset({"MARKET", "STOP_MARKET"})
#: Hợp đồng vĩnh cửu bình thường mang ``deliveryDate`` = 2100-12-25.
PERPETUAL_END = datetime(2100, 1, 1, tzinfo=UTC)


class RulesError(ValueError):
    """Không đọc được bộ lọc. Mang mã ngắn."""


class SymbolRules(Contract):
    symbol: Symbol
    status: Code
    contract_type: Code
    margin_asset: Code
    delivery_at: UtcDatetime
    tick_size: Pos
    min_price: Pos
    max_price: Pos
    step_size: Pos
    min_qty: Pos
    max_qty: Pos
    market_step_size: Pos
    market_min_qty: Pos
    market_max_qty: Pos
    min_notional: Pos
    percent_up: Annotated[Decimal, Field(gt=1)]
    percent_down: Annotated[Decimal, Field(gt=0, lt=1)]
    trigger_protect: Pos
    market_take_bound: Pos
    liquidation_fee: Annotated[Decimal, Field(ge=0)]
    max_orders: Annotated[int, Field(gt=0)]
    order_types: frozenset[Code]

    @model_validator(mode="after")
    def _check(self) -> SymbolRules:
        if self.min_price > self.max_price or self.min_qty > self.max_qty \
                or self.market_min_qty > self.market_max_qty:
            raise ValueError("min > max")
        return self

    @property
    def problem(self) -> str | None:
        """Mã lý do **không được giao dịch** cặp này; ``None`` = bình thường."""
        if self.status != "TRADING":
            return f"STATUS_{self.status}"
        if self.contract_type != "PERPETUAL" or self.margin_asset != "USDT":
            return "NOT_USDT_PERPETUAL"
        if not REQUIRED_ORDER_TYPES <= self.order_types:
            return "ORDER_TYPE_MISSING"
        return None

    @property
    def delist_at(self) -> datetime | None:
        """Giờ sàn sẽ gỡ cặp; ``None`` = chưa có lịch gỡ. Tài liệu Binance (Exchange Information,
        đọc 2026-12-22): khi có thông báo delist, ``deliveryDate`` của hợp đồng vĩnh cửu đổi từ
        mốc 2100 thành giờ gỡ (thấy thật ở PNUTUSDT, gỡ 2026-12-16)."""
        return self.delivery_at if self.delivery_at < PERPETUAL_END else None

    def changed_from(self, old: SymbolRules) -> list[str]:
        return [k for k in type(self).model_fields if getattr(self, k) != getattr(old, k)]


def _num(v: Any) -> Decimal:
    if not isinstance(v, str):
        raise RulesError("BAD_NUMBER")
    try:
        return Decimal(v)
    except InvalidOperation:
        raise RulesError("BAD_NUMBER") from None


def perpetual_ends(info: dict[str, Any]) -> dict[str, datetime | None]:
    """Mọi hợp đồng vĩnh cửu → giờ gỡ, ``None`` = chưa có lịch. Dòng lạ thì bỏ qua: cặp đó thành
    "không biết", không phải "không bị gỡ"."""
    out: dict[str, datetime | None] = {}
    for s in info["symbols"]:
        if not isinstance(s, dict) or not isinstance(s.get("symbol"), str) \
                or not str(s.get("contractType")).endswith("PERPETUAL"):
            continue
        try:
            at = from_epoch_ms(s["deliveryDate"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        out[s["symbol"]] = at if at < PERPETUAL_END else None
    return out


def parse_rules(info: dict[str, Any], symbol: str) -> SymbolRules:
    """Một cặp trong ``exchangeInfo`` → ``SymbolRules``. Thiếu cặp / thiếu bộ lọc / số lạ →
    ``RulesError``, không đoán giá trị mặc định nào."""
    found = [s for s in info["symbols"] if isinstance(s, dict) and s.get("symbol") == symbol]
    if not found:
        raise RulesError("SYMBOL_NOT_LISTED")
    if len(found) > 1:
        raise RulesError("SYMBOL_DUPLICATED")
    s = found[0]
    try:
        f: dict[str, dict[str, Any]] = {}
        for x in s["filters"]:
            if x["filterType"] in f:
                raise RulesError("FILTER_DUPLICATED")
            f[x["filterType"]] = x
        price, lot, mlot = f["PRICE_FILTER"], f["LOT_SIZE"], f["MARKET_LOT_SIZE"]
        pct, limit = f["PERCENT_PRICE"], f["MAX_NUM_ORDERS"]["limit"]
        delivery: datetime = from_epoch_ms(s["deliveryDate"])
        return SymbolRules(
            symbol=symbol, status=s["status"], contract_type=s["contractType"],
            margin_asset=s["marginAsset"], delivery_at=delivery,
            tick_size=_num(price["tickSize"]), min_price=_num(price["minPrice"]),
            max_price=_num(price["maxPrice"]), step_size=_num(lot["stepSize"]),
            min_qty=_num(lot["minQty"]), max_qty=_num(lot["maxQty"]),
            market_step_size=_num(mlot["stepSize"]), market_min_qty=_num(mlot["minQty"]),
            market_max_qty=_num(mlot["maxQty"]), min_notional=_num(f["MIN_NOTIONAL"]["notional"]),
            percent_up=_num(pct["multiplierUp"]), percent_down=_num(pct["multiplierDown"]),
            trigger_protect=_num(s["triggerProtect"]),
            market_take_bound=_num(s["marketTakeBound"]),
            liquidation_fee=_num(s["liquidationFee"]), max_orders=limit,
            order_types=frozenset(s["orderTypes"]))
    except RulesError:
        raise
    except (KeyError, TypeError, ValueError):  # gồm ValidationError của Pydantic
        raise RulesError("BAD_RULES") from None
