"""Trạng thái của một lệnh, **suy ra** từ các việc đã ghi (EXE-03). Không có nguồn nào khác, nên máy
sập rồi mở lại vẫn ra đúng trạng thái đó."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum, unique

from crypto_trading.common.time import floor_epoch_ms
from crypto_trading.contracts.execution import ENDS, OrderPlan, Step, TradeEvent
from crypto_trading.execution.desk import PaidFill


@unique
class StopNote(StrEnum):
    SENT = "SENT"
    LIVE = "LIVE"
    GONE = "GONE"


@dataclass
class Trade:
    plan: OrderPlan
    filled: Decimal | None = None
    order_id: int | None = None
    filled_ms: int = 0
    stops: dict[int, StopNote] = field(default_factory=dict)
    must_close: str | None = None
    closes: int = 0
    incidents: set[str] = field(default_factory=set)
    #: SL đang muốn có, sau các lần dời.
    stop: Decimal = Decimal(0)
    moves: int = 0
    #: Đã từng thấy SL của lệnh này trên sàn.
    seen_live: bool = False
    end: TradeEvent | None = None

    @classmethod
    def replay(cls, events: Iterable[TradeEvent]) -> Trade:
        first, *rest = events
        if first.step is not Step.SEND or first.plan is None:
            raise ValueError("việc đầu tiên phải là SEND")
        t = cls(first.plan, stop=first.plan.stop)
        for e in rest:
            t.apply(e)
        return t

    def apply(self, e: TradeEvent) -> None:
        match e.step:
            case Step.FILLED:  # có thể tới sau NOT_FILLED: lệnh vào tới sàn quá trễ
                self.filled, self.order_id, self.filled_ms = e.qty, e.order_id, e.at_ms or 0
                self.end = None
            case Step.STOP_SEND:
                self.stops[e.n or 0] = StopNote.SENT
            case Step.STOP_LIVE:
                self.stops[e.n or 0], self.seen_live = StopNote.LIVE, True
            case Step.STOP_GONE:
                self.stops[e.n or 0] = StopNote.GONE
            case Step.STOP_MOVE:
                self.stop, self.moves = e.price or self.stop, self.moves + 1
            case Step.MUST_CLOSE:
                self.must_close = self.must_close or e.reason
            case Step.CLOSE_SEND:
                self.closes = max(self.closes, e.n or 0)
            case Step.INCIDENT:
                self.incidents.add(e.reason or "")
            case step if step in ENDS:
                self.end = e
            case step:
                raise ValueError(f"việc lạ: {step}")

    # --- mã trên sàn: tất định, không cần nhớ ---------------------------------------------------

    @property
    def tag(self) -> str:
        return f"ctb{self.plan.trade_id[:24]}"

    @property
    def entry_id(self) -> str:
        return f"{self.tag}-e"

    def stop_id(self, n: int) -> str:
        return f"{self.tag}-s{n}"

    def close_id(self, n: int) -> str:
        return f"{self.tag}-c{n}"

    def own_stop(self, client_id: str) -> int | None:
        """Số thứ tự nếu đây là SL của lệnh này, kể cả khi sổ chưa kịp ghi lúc máy sập."""
        head, _, n = client_id.rpartition("-s")
        return int(n) if head == self.tag and n.isascii() and n.isdigit() else None

    @property
    def next_stop(self) -> int:
        return max(self.stops, default=0) + 1

    @property
    def safe(self) -> bool:
        return self.must_close is None and StopNote.LIVE in self.stops.values()


@dataclass(frozen=True)
class Count:
    """Đếm từ từng lần khớp của sàn."""
    #: Khối lượng lệnh vào đã khớp.
    entry: Decimal
    #: Vị thế còn lại theo các lần khớp, tính cả phần người khác thêm hay bớt.
    net: Decimal
    #: Phần do chính lệnh đóng của bot đóng.
    own: Decimal
    entry_price: Decimal
    exit_price: Decimal | None
    exit_qty: Decimal
    realized: Decimal
    #: Lệnh trên sàn đã đóng phần cuối cùng, và lúc đó theo giờ sàn.
    last_order: int | None
    last_ms: int
    #: Phí USDT của lệnh vào và mọi lần đóng; ``None`` = có lần trả bằng đồng khác.
    fee: Decimal | None

    @property
    def mine(self) -> Decimal:
        """Phần của bot còn mở. Người khác đóng bớt thì tính là bớt phần thêm của họ trước."""
        return max(Decimal(0), min(self.net, self.entry - self.own))

    def done(self, held: Decimal) -> bool:
        """Hết phần của bot: cả danh sách lần khớp lẫn vị thế đều nói vậy, hoặc bot đã tự đóng đủ
        và phần còn lại là của người khác."""
        return self.mine == 0 and (held <= 0 or self.own >= self.entry)


def count(plan: OrderPlan, order_id: int, filled: Decimal, own_orders: set[int],
          fills: list[PaidFill]) -> Count | None:
    """``None`` = sàn chưa trả đủ các lần khớp của lệnh vào, chưa kết luận được gì."""
    buy = plan.side.sign > 0
    entry = [f for f in fills if f.order_id == order_id]
    got = sum((f.qty for f in entry), Decimal(0))
    if not entry or got < filled:
        return None
    after = [f for f in fills if f.fill_id >= entry[0].fill_id]  # bỏ lần khớp của lệnh trước
    out = [f for f in after if f.buy is not buy]
    out_qty = sum((f.qty for f in out), Decimal(0))
    fees = [f.fee for f in (*entry, *out)]
    return Count(
        entry=got, net=sum((f.qty for f in after if f.buy is buy), Decimal(0)) - out_qty,
        own=sum((f.qty for f in out if f.order_id in own_orders), Decimal(0)),
        entry_price=sum((f.qty * f.price for f in entry), Decimal(0)) / got,
        exit_price=sum((f.qty * f.price for f in out), Decimal(0)) / out_qty if out else None,
        exit_qty=out_qty, realized=sum((f.realized for f in out), Decimal(0)),
        last_order=out[-1].order_id if out else None,
        last_ms=floor_epoch_ms(out[-1].at) if out else 0,
        fee=None if None in fees else sum(fees, Decimal(0)))
