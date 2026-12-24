"""Gộp từng lần khớp thành **lệnh**: từ lúc vị thế mở tới lúc về 0 (MAN-06). Hàm thuần.

Một lệnh có thể vào nhiều lần, đóng nhiều lần, kéo qua nhiều ngày. Lãi lỗ lấy từ các dòng của sổ lãi
lỗ (``Income``) rồi chia về từng lệnh, nên cộng mọi lệnh và phần không chia được luôn ra đúng tổng
của sổ. Thiếu lần khớp thì lệnh đó mang ``whole = False`` và không vào thống kê, không đoán.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from crypto_trading.account.ledger import FEE, FUNDING, TRADING, USDT
from crypto_trading.account.parse import Fill, Income, StopHit
from crypto_trading.common.enums import Side

ZERO, UNIT = Decimal(0), Decimal("0.00000001")
#: Hai loại dòng lãi lỗ luôn đi kèm một lần khớp.
FROM_FILLS = ("REALIZED_PNL", FEE)
#: Lãi lỗ một lần đóng lệch dưới 0,01, hoặc dưới một phần triệu giá trị của nó, là do sàn làm tròn
#: giá vào trung bình.
ROUNDING, ROUGH = Decimal("0.01"), Decimal("0.000001")
#: Dòng ghi sau khi đóng (phí thanh lý…) vẫn thuộc lệnh vừa đóng nếu trễ không quá chừng này.
AFTER = timedelta(minutes=1)


@dataclass(frozen=True)
class StopFill:
    trigger: Decimal
    #: Giá khớp trung bình.
    price: Decimal
    #: Phần trăm giá kích hoạt; dương = khớp xấu hơn giá đã đặt.
    slip: Decimal
    at: datetime


@dataclass
class Trade:
    symbol: str
    side: Side
    #: ``False``: hai chiều, vị thế của chiều kia có thể mở cùng lúc.
    one_way: bool
    opened_at: datetime
    closed_at: datetime | None = None
    #: Có đủ các lần khớp từ lúc mở.
    whole: bool = True
    #: Lớn nhất lúc giữ; tổng đã vào; tổng đã ra.
    qty: Decimal = ZERO
    bought: Decimal = ZERO
    paid: Decimal = ZERO
    sold: Decimal = ZERO
    got: Decimal = ZERO
    #: Phần đóng của từng lệnh trên sàn: khối lượng, giá trị.
    exits: dict[int, tuple[Decimal, Decimal]] = field(default_factory=dict)
    #: USDT, đã trừ phí và cộng funding.
    result: Decimal = ZERO
    fees: Decimal = ZERO
    funding: Decimal = ZERO
    #: Có dòng tính bằng đồng chưa quy ra USDT được.
    unpriced: bool = False

    @property
    def entry(self) -> Decimal | None:
        return self.paid / self.bought if self.bought else None

    @property
    def exit(self) -> Decimal | None:
        return self.got / self.sold if self.sold else None

    def leave(self, f: Fill, qty: Decimal) -> None:
        self.sold += qty
        self.got += qty * f.price
        q, v = self.exits.get(f.order_id, (ZERO, ZERO))
        self.exits[f.order_id] = q + qty, v + qty * f.price


@dataclass
class _Live:
    """Phần đang giữ của một lệnh."""
    trade: Trade
    left: Decimal = ZERO
    #: Giá vào trung bình của phần đang giữ; đóng bớt không làm nó đổi.
    mean: Decimal = ZERO

    def enter(self, f: Fill, qty: Decimal) -> None:
        self.mean = (self.mean * self.left + f.price * qty) / (self.left + qty)
        self.left += qty
        t = self.trade
        t.bought += qty
        t.paid += qty * f.price
        t.qty = max(t.qty, self.left)

    def off(self, f: Fill, qty: Decimal) -> bool:
        mine = self.trade.side.sign * (f.price - self.mean) * qty
        return abs(mine - f.realized) > max(ROUNDING, f.price * qty * ROUGH)


@dataclass(frozen=True)
class Grouped:
    #: Cũ → mới theo lúc mở.
    trades: tuple[Trade, ...]
    #: (cặp, mã lần khớp) → các lệnh dùng lần khớp đó và phần khối lượng của mỗi lệnh. Hai phần khi
    #: một lần khớp vừa đóng lệnh cũ vừa mở lệnh ngược lại; phần đóng đứng trước.
    parts: Mapping[tuple[str, str], tuple[tuple[Trade, Decimal], ...]]


def group(fills: Iterable[Fill]) -> Grouped:
    """``fills`` của một tài khoản, thứ tự nào cũng được.

    Mỗi lần đóng, sàn cho biết lãi lỗ nó tính. Tính lại từ giá vào trung bình của ta mà lệch nghĩa
    là thiếu lần khớp ở trước: lệnh đang gộp dở thành ``whole = False`` và làm lại từ đó.
    """
    trades: list[Trade] = []
    parts: dict[tuple[str, str], tuple[tuple[Trade, Decimal], ...]] = {}
    live: dict[tuple[str, str], _Live] = {}

    for f in sorted(fills, key=lambda f: (f.at, f.fill_id)):
        k = f.symbol, f.position_side
        one_way = f.position_side == "BOTH"
        toward = Side.LONG if f.buy else Side.SHORT  # chiều mà lần khớp này đẩy vị thế tới
        used: list[tuple[Trade, Decimal]] = []
        x = live.get(k)
        # Hai chiều: chiều của vị thế đã nói sẵn, lần khớp ngược chiều đó là đóng.
        closing = f.realized != 0 or (
            (x is not None and x.trade.side is not toward) if one_way
            else Side(f.position_side) is not toward)
        if x is not None and closing:
            t, out = x.trade, min(f.qty, x.left)
            over = f.qty - out
            if t.side is toward or x.off(f, out) or (over > 0 and not one_way):
                t.whole, t.closed_at = False, f.at
                live.pop(k)
                x, closing = None, f.realized != 0 or not one_way
                if closing and t.side is not toward:  # vẫn là lần đóng của lệnh này
                    t.leave(f, f.qty)
                    parts[f.symbol, str(f.fill_id)] = ((t, f.qty),)
                    continue
            else:
                t.leave(f, out)
                used.append((t, out))
                x.left -= out
                if x.left == 0:
                    t.closed_at = f.at
                    live.pop(k)
                if over > 0:
                    new = Trade(f.symbol, toward, one_way, f.at)
                    trades.append(new)
                    live[k] = _Live(new)
                    live[k].enter(f, over)
                    used.append((new, over))
                parts[f.symbol, str(f.fill_id)] = tuple(used)
                continue
        if closing:  # đóng một vị thế mở từ trước lịch sử đang có
            t = Trade(f.symbol, Side.SHORT if f.buy else Side.LONG, one_way, f.at, f.at, False)
            trades.append(t)
            t.leave(f, f.qty)
        else:
            if x is None:
                live[k] = x = _Live(Trade(f.symbol, toward, one_way, f.at))
                trades.append(x.trade)
            t = x.trade
            x.enter(f, f.qty)
        parts[f.symbol, str(f.fill_id)] = ((t, f.qty),)
    return Grouped(tuple(trades), parts)


def _at(trades: Sequence[Trade], symbol: str, at: datetime) -> Trade | None:
    """Lệnh đang mở lúc ``at``, hoặc vừa đóng. Hai lệnh cùng mở (hai chiều) thì không đoán."""
    mine = [t for t in trades if t.symbol == symbol and t.opened_at <= at]
    on = [t for t in mine if t.closed_at is None or at <= t.closed_at]
    if not on:
        on = [t for t in mine if t.closed_at is not None and at <= t.closed_at + AFTER][-1:]
    return on[0] if len(on) == 1 else None


def share_out(g: Grouped, rows: Iterable[Income], prices: Mapping[str, Decimal]) -> Decimal:
    """Chia các dòng lãi lỗ về từng lệnh. Trả tổng phần **không** thuộc lệnh nào."""
    alone = ZERO
    for r in rows:
        if r.kind not in TRADING:
            continue
        price = Decimal(1) if r.asset == USDT else prices.get(r.asset)
        value = ZERO if price is None else r.amount * price
        if r.kind in FROM_FILLS and r.trade_id:
            found = g.parts.get((r.symbol, r.trade_id), ())  # chưa đọc được lần khớp thì không đoán
            if r.kind != FEE:
                found = found[:1]  # chỉ phần đóng mới có lãi lỗ
        else:
            t = _at(g.trades, r.symbol, r.at) if r.symbol else None
            found = ((t, Decimal(1)),) if t is not None else ()
        if not found:
            alone += value
            continue
        whole, rest = sum((q for _, q in found), ZERO), value
        for n, (t, q) in enumerate(found):
            last = n == len(found) - 1
            x = rest if last else (value * q / whole).quantize(UNIT, ROUND_HALF_EVEN)
            rest -= x
            t.result += x
            t.fees += x if r.kind == FEE else ZERO
            t.funding += x if r.kind == FUNDING else ZERO
            t.unpriced |= price is None
    return alone


def stop_fills(t: Trade, hits: Mapping[tuple[str, int], StopHit]) -> tuple[StopFill, ...]:
    """SL nào đã đóng lệnh này, khớp lệch giá kích hoạt bao nhiêu. ``hits`` theo (cặp, mã lệnh)."""
    out = []
    for order_id, (qty, value) in t.exits.items():
        if (h := hits.get((t.symbol, order_id))) is not None:
            price = value / qty
            out.append(StopFill(h.trigger, price,
                                t.side.sign * (h.trigger - price) / h.trigger * 100, h.at))
    return tuple(sorted(out, key=lambda x: x.at))
