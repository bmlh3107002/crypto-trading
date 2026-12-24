"""Đọc hiểu số liệu tài khoản sàn trả về (MAN-03). Thuần, không gọi mạng.

Thiếu trường, sai kiểu, số lạ → ``BadData`` nêu tên trường: bỏ **cả** lần đọc, không đoán, không
thay bằng 0. Tên trường lấy từ thư viện Python chính thức của Binance (đọc 2026-12-23).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from crypto_trading.common.enums import Side
from crypto_trading.common.time import from_epoch_ms
from crypto_trading.contracts.account import (
    AccountPosition,
    AssetBalance,
    ExitKind,
    ExitNote,
    ExitOrder,
    Protection,
)

_NUMBER = re.compile(r"-?\d{1,30}(\.\d{1,30})?([eE][+-]?\d{1,2})?")
_STOPS = {"STOP_MARKET": ExitKind.STOP, "STOP": ExitKind.STOP,
          "TAKE_PROFIT_MARKET": ExitKind.TAKE_PROFIT, "TAKE_PROFIT": ExitKind.TAKE_PROFIT}
#: Loại đặt bằng lệnh giới hạn khi kích hoạt.
_LIMITED = frozenset({"STOP", "TAKE_PROFIT"})


class BadData(ValueError):
    """Sàn trả số liệu bot không hiểu. Chỉ mang tên trường, không mang giá trị."""


def rows(data: Any, what: str) -> list[Mapping[str, Any]]:
    if not isinstance(data, list) or not all(isinstance(r, Mapping) for r in data):
        raise BadData(what)
    return data


def num(row: Mapping[str, Any], name: str) -> Decimal:
    v = row.get(name)
    if not isinstance(v, str) or not _NUMBER.fullmatch(v):
        raise BadData(name)
    return Decimal(v)


def _positive(row: Mapping[str, Any], name: str) -> Decimal:
    if (v := num(row, name)) <= 0:
        raise BadData(name)
    return v


def flag(row: Mapping[str, Any], name: str) -> bool:
    if not isinstance(v := row.get(name), bool):
        raise BadData(name)
    return v


def text(row: Mapping[str, Any], name: str) -> str:
    if not isinstance(v := row.get(name), str) or not v:
        raise BadData(name)
    return v


@dataclass(frozen=True)
class Balances:
    wallet: Decimal
    available: Decimal
    unrealized: Decimal
    others: tuple[AssetBalance, ...]


def balances(account: Mapping[str, Any]) -> Balances:
    found: dict[str, Mapping[str, Any]] = {}
    for r in rows(account.get("assets"), "assets"):
        if (name := text(r, "asset")) in found:
            raise BadData("assets")
        found[name] = r
    others = tuple(AssetBalance(asset=n, wallet=w) for n, r in found.items()
                   if n != "USDT" and (w := num(r, "walletBalance")) != 0)
    if (usdt := found.get("USDT")) is None:  # sàn có thể bỏ qua tài sản có số dư 0
        return Balances(Decimal(0), Decimal(0), Decimal(0), others)
    return Balances(num(usdt, "walletBalance"), num(usdt, "availableBalance"),
                    num(usdt, "unrealizedProfit"), others)


def open_amounts(data: Any) -> dict[tuple[str, str], Decimal]:
    """(cặp, ``positionSide``) → khối lượng có dấu, chỉ các vị thế đang mở."""
    out: dict[tuple[str, str], Decimal] = {}
    for r in rows(data, "positions"):
        amount = num(r, "positionAmt")
        if amount == 0:
            continue
        if (key := (text(r, "symbol"), text(r, "positionSide"))) in out:
            raise BadData("positions")
        out[key] = amount
    return out


@dataclass(frozen=True)
class Funding:
    """Funding dự kiến của kỳ đang chạy. Dương: bên mua trả bên bán."""
    rate: Decimal
    due_at: datetime


def funding(row: Mapping[str, Any], symbol: str) -> Funding | None:
    """``None``: hợp đồng không có funding (đáo hạn theo quý)."""
    if row.get("symbol") != symbol:
        raise BadData("symbol")
    due = row.get("nextFundingTime")
    if isinstance(due, bool) or not isinstance(due, int) or due < 0:
        raise BadData("nextFundingTime")
    return Funding(num(row, "lastFundingRate"), from_epoch_ms(due)) if due else None


@dataclass(frozen=True)
class Income:
    """Một dòng làm đổi số dư ví Futures: lãi lỗ, phí, funding, nạp, rút…"""
    kind: str
    tran_id: str
    #: Rỗng khi dòng không thuộc cặp nào (nạp, rút).
    symbol: str
    asset: str
    amount: Decimal
    at: datetime
    trade_id: str

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        """Sàn nói ``tranId`` là duy nhất trong một loại; thêm các phần khác cho chắc, vì một lần
        đổi đồng có thể ghi hai dòng cùng mã."""
        return self.kind, self.tran_id, self.symbol, self.asset, self.trade_id


#: Số lẻ tối đa bảng ``account_income`` giữ được.
INCOME_PLACES = 18


def income(row: Mapping[str, Any]) -> Income:
    def maybe(name: str) -> str:
        if not isinstance(v := row.get(name), str) or len(v) > 40:
            raise BadData(name)
        return v
    tran, at, amount = row.get("tranId"), row.get("time"), num(row, "income")
    if isinstance(tran, bool) or not isinstance(tran, int):
        raise BadData("tranId")
    if isinstance(at, bool) or not isinstance(at, int) or at <= 0:
        raise BadData("time")
    if -amount.as_tuple().exponent > INCOME_PLACES or abs(amount) >= Decimal(10) ** 18:
        raise BadData("income")
    kind, asset = text(row, "incomeType"), text(row, "asset")
    if len(kind) > 40 or len(asset) > 20:
        raise BadData("incomeType")
    return Income(kind, str(tran), maybe("symbol"), asset, amount, from_epoch_ms(at),
                  maybe("tradeId"))


@dataclass(frozen=True)
class Fill:
    """Một lần khớp. Tiền trong thống kê lấy từ ``Income`` cùng ``trade_id``, không lấy ở đây, để
    luôn cộng lại đúng bằng sổ lãi lỗ; ``realized`` chỉ để biết có thiếu lần khớp nào không."""
    symbol: str
    fill_id: int
    order_id: int
    buy: bool
    #: ``BOTH`` (một chiều), ``LONG`` hoặc ``SHORT`` (hai chiều).
    position_side: str
    price: Decimal
    qty: Decimal
    #: Lãi lỗ sàn tính ở lần khớp này, theo đồng ký quỹ. Khác 0 = nó đóng bớt vị thế; 0 = mở thêm,
    #: hoặc đóng đúng giá vào.
    realized: Decimal
    at: datetime


@dataclass(frozen=True)
class StopHit:
    """SL đã chạm và thành lệnh thật ``order_id``."""
    symbol: str
    algo_id: int
    order_id: int
    trigger: Decimal
    at: datetime


def _id(v: Any, name: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 < v < 2 ** 63:
        raise BadData(name)
    return v


def fill(row: Mapping[str, Any], symbol: str) -> Fill:
    if row.get("symbol") != symbol:
        raise BadData("symbol")
    if (side := row.get("side")) not in ("BUY", "SELL"):
        raise BadData("side")
    if (where := row.get("positionSide")) not in ("BOTH", "LONG", "SHORT"):
        raise BadData("positionSide")
    return Fill(symbol, _id(row.get("id"), "id"), _id(row.get("orderId"), "orderId"),
                side == "BUY", where, _kept(_positive(row, "price"), "price"),
                _kept(_positive(row, "qty"), "qty"),
                _kept(num(row, "realizedPnl"), "realizedPnl"),
                from_epoch_ms(_id(row.get("time"), "time")))


def stop_hit(row: Mapping[str, Any], symbol: str) -> StopHit | None:
    """``None``: không phải SL đã chạm. Trailing không tính: giá kích hoạt của nó chạy theo giá."""
    if row.get("symbol") != symbol:
        raise BadData("symbol")
    if _STOPS.get(row.get("orderType")) is not ExitKind.STOP or not row.get("actualOrderId"):
        return None
    if not isinstance(o := row["actualOrderId"], str) or not o.isascii() or not o.isdigit():
        raise BadData("actualOrderId")
    return StopHit(symbol, _id(row.get("algoId"), "algoId"), _id(int(o), "actualOrderId"),
                   _kept(_positive(row, "triggerPrice"), "triggerPrice"),
                   from_epoch_ms(_id(row.get("triggerTime"), "triggerTime")))


def changed_ms(row: Mapping[str, Any]) -> int:
    """Lần đổi cuối của một SL / TP: sàn lọc và xếp ``allAlgoOrders`` theo mốc này."""
    return _id(row.get("updateTime"), "updateTime")


def _kept(v: Decimal, name: str) -> Decimal:
    """Vừa cột ``Numeric(36, 18)``."""
    if -v.as_tuple().exponent > INCOME_PLACES or abs(v) >= Decimal(10) ** 18:
        raise BadData(name)
    return v


def _side(position_side: str, amount: Decimal) -> Side:
    if position_side == "BOTH":
        return Side.LONG if amount > 0 else Side.SHORT
    if position_side == "SHORT":
        return Side.SHORT
    if position_side == "LONG" and amount > 0:
        return Side.LONG
    raise BadData("positionSide")


def _exit(o: Mapping[str, Any], *, algo: bool, side: Side, one_way: bool,
          liquidation: Decimal | None) -> ExitOrder:
    """Một lệnh chờ đúng chiều đóng. ``algo`` = lấy từ danh sách SL / TP riêng; danh sách lệnh
    thường gọi cùng thứ đó bằng tên trường khác."""
    kind_name, trigger_name, qty_name, status_name = (
        ("orderType", "triggerPrice", "quantity", "algoStatus") if algo
        else ("type", "stopPrice", "origQty", "status"))
    name = text(o, kind_name)
    if name == "TRAILING_STOP_MARKET":
        return ExitOrder(kind=ExitKind.TRAILING)
    if name == "LIMIT" and not algo:
        return ExitOrder(kind=ExitKind.LIMIT, limit=_positive(o, "price"),
                         qty=_positive(o, qty_name))
    if name not in _STOPS:
        return ExitOrder(kind=ExitKind.OTHER)
    kind, trigger = _STOPS[name], _positive(o, trigger_name)
    closes_all = flag(o, "closePosition")
    bad = []
    if text(o, status_name) != "NEW":
        bad.append(ExitNote.NOT_ACTIVE)
    if kind is ExitKind.STOP and liquidation is not None \
            and (trigger - liquidation) * side.sign <= 0:
        bad.append(ExitNote.AFTER_LIQUIDATION)
    weak = [note for note, on in (
        (ExitNote.MAY_NOT_FILL, name in _LIMITED),
        (ExitNote.CAN_OPEN_NEW, one_way and not closes_all and not flag(o, "reduceOnly")),
        (ExitNote.PRICE_PROTECT, flag(o, "priceProtect"))) if on]
    return ExitOrder(kind=kind, trigger=trigger,
                     limit=_positive(o, "price") if name in _LIMITED else None,
                     qty=None if closes_all else _positive(o, qty_name), closes_all=closes_all,
                     counted=kind is ExitKind.STOP and not bad, notes=(*bad, *weak))


def position(row: Mapping[str, Any], config: Any, orders: Any, algo_orders: Any
             ) -> AccountPosition:
    """Một vị thế đang mở, cùng isolated / cross, đòn bẩy và các lệnh chờ của cặp đó."""
    symbol, position_side = text(row, "symbol"), text(row, "positionSide")
    amount = num(row, "positionAmt")
    side, qty = _side(position_side, amount), abs(amount)
    liquidation = num(row, "liquidationPrice")
    liquidation = liquidation if liquidation > 0 else None

    cfg = [c for c in rows(config, "symbolConfig") if c.get("symbol") == symbol]
    if len(cfg) != 1 or cfg[0].get("marginType") not in ("ISOLATED", "CROSSED"):
        raise BadData("marginType")
    leverage = cfg[0].get("leverage")
    if isinstance(leverage, bool) or not isinstance(leverage, int) or leverage < 1:
        raise BadData("leverage")
    isolated = cfg[0]["marginType"] == "ISOLATED"

    closing = "SELL" if side is Side.LONG else "BUY"
    exits: list[ExitOrder] = []
    others = 0
    for algo, data in ((True, algo_orders), (False, orders)):
        for o in rows(data, "openAlgoOrders" if algo else "openOrders"):
            if text(o, "symbol") != symbol:
                raise BadData("symbol")
            if (text(o, "side"), text(o, "positionSide")) == (closing, position_side):
                exits.append(_exit(o, algo=algo, side=side, one_way=position_side == "BOTH",
                                   liquidation=liquidation))
            else:
                others += 1
    covered = _covered(qty, exits)
    return AccountPosition(
        symbol=symbol, side=side, qty=qty, entry=_positive(row, "entryPrice"),
        mark=_positive(row, "markPrice"), liquidation=liquidation, leverage=leverage,
        isolated=isolated, margin=_positive(row, "isolatedWallet") if isolated else None,
        margin_asset=text(row, "marginAsset"), notional=abs(num(row, "notional")),
        unrealized=num(row, "unRealizedProfit"), covered=covered,
        protection=(Protection.FULL if covered == qty else
                    Protection.PARTIAL if covered > 0 else Protection.NONE),
        exits=tuple(exits), other_orders=others)


def _covered(qty: Decimal, exits: Sequence[ExitOrder]) -> Decimal:
    stops = [e for e in exits if e.counted]
    if any(e.closes_all for e in stops):
        return qty
    return min(qty, sum((e.qty for e in stops if e.qty is not None), Decimal(0)))
