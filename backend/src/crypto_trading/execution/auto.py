"""Bot tự quyết vào lệnh trên sàn demo (EXE-04, EXE-05). Chạy sau mỗi nhịp của ``Keeper``, trong
cùng luồng, nên không bao giờ có hai nơi cùng gửi lệnh.

Mỗi nhịp: khép sổ rủi ro cho lệnh đã xong → theo lệnh đang giữ khi nến H4 vừa đóng (dời SL, hoặc ra)
→ vào lệnh nếu được. Không giữ trạng thái nào quan trọng trong bộ nhớ: mọi thứ đọc lại từ sổ rủi ro
và sổ lệnh.

Đủ ``NEEDED`` lệnh tập rồi mới tới lệnh cổng duyệt đã duyệt (DEC-80), mỗi tuần một luật (DEC-89).
Lệnh đang giữ luôn theo luật đã mở nó, kể cả khi tuần đã sang luật khác.
Thiết kế: ``docs/thiet-ke/30-bot-tu-danh.md``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum, unique

from binance_gateway.errors import GatewayError
from sqlalchemy.exc import SQLAlchemyError

from crypto_trading.account.parse import BadData
from crypto_trading.common.time import Clock, from_epoch_ms, utcnow
from crypto_trading.contracts.candle import Candle
from crypto_trading.contracts.decision import Decision, Outcome
from crypto_trading.contracts.execution import ENDS, OrderPlan, TradeEvent
from crypto_trading.contracts.symbol_rules import RulesError
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.execution.keeper import Keeper, Why
from crypto_trading.risk import budget, policy
from crypto_trading.risk.sizing import stop_on_tick
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.execution import ExecutionStore
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.strategy import breakout, drill, reversal, rotation

log = logging.getLogger("crypto_trading.auto")

#: Đã duyệt mà chừng này chưa vào được thì bỏ: giá dùng để tính cỡ lệnh đã cũ.
APPROVED_FOR = timedelta(minutes=2)
#: Giá đánh dấu của sàn demo được xấu hơn giá đã tính cỡ lệnh tối đa chừng này.
WORSE = Decimal("0.001")
RETRY = timedelta(minutes=1)
BALANCE_EVERY = timedelta(minutes=1)


@unique
class Wait(StrEnum):
    """Vì sao lúc này chưa vào lệnh; lý do từ chối cụ thể của phần gửi lệnh thì giữ nguyên mã."""
    HOLDING = "HOLDING"
    NOT_ACTIVE = "NOT_ACTIVE"
    BLOCKED = "BLOCKED"
    NEXT_HOUR = "NEXT_HOUR"
    NO_SIGNAL = "NO_SIGNAL"
    NOT_READ = "NOT_READ"
    DB = "DB"


def net(e: TradeEvent) -> Decimal | None:
    """Lãi lỗ sau phí và funding của một lệnh đã đóng; ``None`` = sàn không cho biết đủ."""
    if e.realized is None or e.fee is None or e.funding is None:
        return None
    return e.realized - e.fee + e.funding


def booked(e: TradeEvent) -> Decimal | None:
    """Số ghi vào sổ rủi ro. Thiếu phí hay funding thì lấy mức dự phòng của luật rủi ro: thà ghi lỗ
    nhiều hơn. ``None`` = không có lần khớp nào giải thích, không có số để ghi."""
    if e.realized is None or e.entry is None or e.price is None or e.qty is None:
        return None
    c = policy.COSTS
    fee = e.fee if e.fee is not None else c.taker_fee * e.qty * (e.entry + e.price)
    funding = e.funding if e.funding is not None else -c.funding * e.qty * max(e.entry, e.price)
    return e.realized - fee + funding


def order_plan(d: Decision) -> OrderPlan:
    o, p = d.order, d.proposal
    if d.outcome is not Outcome.APPROVED or o is None:
        raise ValueError("chỉ dựng lệnh từ quyết định đã duyệt")
    return OrderPlan(
        trade_id=p.proposal_id, source=p.strategy, symbol=p.symbol, side=p.side, qty=o.qty,
        stop=o.stop, leverage=o.leverage, worst_price=o.entry * (1 + p.side.sign * WORSE),
        valid_until=min(p.expires_at, d.at + APPROVED_FOR),
        exit_at=rotation.exit_at(p.strategy, p.bar_close))


class Auto:
    def __init__(self, keeper: Keeper, desk: DemoDesk, store: ExecutionStore, ledger: RiskLedger,
                 decisions: DecisionStore, *, active: Callable[[], bool],
                 may_open: Callable[[str], bool],
                 candles: Callable[[str, datetime], Sequence[Candle]],
                 clock: Clock = utcnow) -> None:
        """``active``: Safety đang ACTIVE. ``may_open``: mọi cổng chặn của một cặp. ``candles``: nến
        H4 đã đóng của **sàn thật** (DEC-12)."""
        self._keeper, self._desk, self._store, self._ledger = keeper, desk, store, ledger
        self._decisions, self._active, self._may_open = decisions, active, may_open
        self._candles, self._clock = candles, clock
        self._started = clock()
        self._retry_at: datetime | None = None
        self._refused: dict[str, str] = {}
        self._balance_at: datetime | None = None
        #: Vì sao chưa vào lệnh, và số dư ví demo; chỉ để hiện.
        self.waiting: str | None = None
        self.balance: Decimal | None = None

    def step(self) -> None:
        for action in (self._settle, self._follow_rule, self._enter, self._look):
            try:
                action()
            except SQLAlchemyError as e:
                self.waiting = Wait.DB.value
                log.error("chưa đọc được sổ", extra={"error_type": type(e).__name__})
                return
            except (GatewayError, BadData, RulesError) as e:
                self.waiting = Wait.NOT_READ.value
                log.warning("chưa đọc được sàn demo", extra={"error_type": type(e).__name__})
                return

    # --- khép sổ --------------------------------------------------------------------------------

    def _settle(self) -> None:
        now = self._clock()
        for trade_id, start in budget.held(self._ledger.events()).items():
            events = self._store.events(trade_id)
            if not events:  # đã duyệt, chưa gửi
                d = self._decisions.latest([trade_id]).get(trade_id)
                if start.at < self._started:
                    # Sập máy sau khi duyệt: giá đã khác, không vào nữa.
                    self._ledger.release(trade_id, "RESTARTED")
                elif d is None or d.order is None or now >= order_plan(d).valid_until:
                    self._ledger.release(trade_id, self._refused.pop(trade_id, "NOT_SENT"))
                continue
            end = events[-1]
            if end.step not in ENDS:
                continue
            if (pnl := booked(end)) is not None:
                self._ledger.close(trade_id, pnl)
            else:  # không khớp, hoặc không có lần khớp nào giải thích
                self._ledger.release(trade_id, end.reason or end.step.value)

    # --- theo lệnh đang giữ ---------------------------------------------------------------------

    def _follow_rule(self) -> None:
        """Sau mỗi nến H4 đóng **kể từ lúc vào**: ``breakout-1`` dời SL, ``reversal-1`` ra khi
        giá đã về đường trung bình. Giờ tự đóng nằm trong kế hoạch lệnh, ``Keeper`` lo."""
        t = self._keeper.trade
        if t is None or t.end is not None or t.filled is None or t.must_close is not None \
                or t.plan.source not in (breakout.STRATEGY, reversal.STRATEGY):
            return
        rows = self._candles(t.plan.symbol, self._clock())
        entered = from_epoch_ms(t.filled_ms)
        if not rows or rows[-1].close_time <= entered:
            return
        if t.plan.source == reversal.STRATEGY:
            if reversal.reached(t.plan.side, rows, entered) \
                    and not self._keeper.close(Why.AT_MIDDLE.value):
                self._keeper.kick()
            return
        level = breakout.trail(t.plan.side, t.stop, rows)
        if level != t.stop:
            tick = self._desk.rules(t.plan.symbol).tick_size
            if self._keeper.move_stop(stop_on_tick(t.plan.side, level, tick)):
                self._keeper.kick()

    # --- vào lệnh -------------------------------------------------------------------------------

    def _enter(self) -> None:
        t = self._keeper.trade
        if t is not None and t.end is None:
            self.waiting = Wait.HOLDING.value
        elif self._keeper.problem is not None:
            self.waiting = Wait.NOT_READ.value
        elif not self._active():
            self.waiting = Wait.NOT_ACTIVE.value
        elif self._store.closed(drill.DRILL) < drill.NEEDED:
            self.waiting = self._drill()
        else:
            self.waiting = self._approved()

    def _drill(self) -> str:
        now = self._clock()
        trade_id, symbol, _ = drill.turn(now)
        if self._store.events(trade_id):
            return Wait.NEXT_HOUR.value
        if self._retry_at is not None and now < self._retry_at and self.waiting is not None:
            return self.waiting
        if not self._may_open(symbol):
            return Wait.BLOCKED.value
        self._retry_at = now + RETRY
        got = self._keeper.open(drill.plan(now, self._desk.mark(symbol), self._desk.rules(symbol)))
        self._follow()
        return Wait.HOLDING.value if got.ok else got.reason or Wait.NOT_READ.value

    def _approved(self) -> str:
        for trade_id in budget.held(self._ledger.events()):
            if self._store.events(trade_id):
                continue
            d = self._decisions.latest([trade_id])[trade_id]
            got = self._keeper.open(order_plan(d))
            self._follow()
            if got.ok:
                return Wait.HOLDING.value
            self._refused[trade_id] = got.reason or "NOT_SENT"
            return self._refused[trade_id]
        return Wait.NO_SIGNAL.value

    def _follow(self) -> None:
        """Lệnh vừa gửi mà chưa yên thì phần giữ lệnh phải chạy ngay, không đợi hết nhịp."""
        t = self._keeper.trade
        if t is not None and t.end is None:
            self._keeper.kick()

    def _look(self) -> None:
        now = self._clock()
        if self._balance_at is None or now - self._balance_at >= BALANCE_EVERY:
            self._balance_at = now
            self.balance = self._desk.balance()
