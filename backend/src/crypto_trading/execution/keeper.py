"""Giữ **một** lệnh cho an toàn, từ lúc gửi tới lúc đóng (EXE-03). Thiết kế:
``docs/thiet-ke/29-giu-lenh-an-toan.md``.

Ý chính: mỗi nhịp đọc sổ và đọc sàn rồi làm **việc kế tiếp**. Vừa khởi động lại sau khi sập máy cũng
là một nhịp như mọi nhịp khác, không có đường xử lý riêng.

- ``SEND`` ghi xong mới gửi lệnh vào, và không bao giờ gửi lần hai: sàn không chống gửi trùng.
- Đang giữ vị thế thì việc bảo vệ đi trước, ghi sổ đi sau: DB hỏng không được cản SL hay lệnh đóng.
  Các việc chưa ghi được giữ trong bộ nhớ, ghi lại ở nhịp sau, đúng thứ tự.
- Không biết thì không kết luận: chưa rõ lệnh vào thì hỏi lại; vị thế trống mà sàn chưa có lần khớp
  nào giải thích thì đợi.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum, unique
from typing import Any

from binance_gateway.errors import ClockNotSyncedError, GatewayError, IpBannedError
from binance_orders.confirm import confirm
from binance_orders.errors import OrderRejectedError, OutcomeUnknownError
from binance_orders.models import OrderState, StopState
from sqlalchemy.exc import SQLAlchemyError

from crypto_trading.account.parse import BadData
from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.common.ids import new_id
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.contracts.execution import OrderPlan, Step, TradeEvent
from crypto_trading.contracts.symbol_rules import RulesError
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.execution.trade import Count, StopNote, Trade, count
from crypto_trading.risk.policy import PREFER
from crypto_trading.storage.execution import ExecutionStore, TradeOpenError

log = logging.getLogger("crypto_trading.execution")

EVERY, SOON = 10.0, 1.0
STOP_DEADLINE = 5.0  # DEC-82
CLOSE_BUDGET = 20.0
ASK_MS = 30_000
#: Vị thế trống mà sàn không trả lần khớp nào giải thích: quá chừng này thì coi là đã mất (sàn xóa
#: số dư demo), không tính là lỗ.
UNEXPLAINED = 120.0
#: SL đã chạm mà vị thế còn: quá chừng này thì tự đóng.
FIRING = 5.0
#: Trong chừng này sau khi kết luận "không khớp" mà thấy vị thế thì hỏi lại lệnh vào.
LATE = timedelta(minutes=10)
FILL_SLACK_MS = 60_000
HOUR_MS = 3_600_000
#: Đóng sát giờ thu funding thì đợi chừng này cho sàn ghi xong rồi mới chốt lãi lỗ.
FUNDING_LAG_MS = 60_000
#: Không đọc được funding quá lâu thì khép lệnh, ghi funding là chưa biết.
FUNDING_BUDGET = 120.0
#: Vị thế đã hết mà sàn chưa ghi xong SL nào đóng: hỏi lại chừng này rồi mới kết luận.
WHO_BUDGET = 60.0
#: Dời SL bị từ chối thì thử thưa dần; SL cũ vẫn còn trên sàn.
SHIFT_AGAIN, SHIFT_MAX = 10.0, 600.0
LATE_CLOCK = "TIMESTAMP_OUT_OF_WINDOW"


@unique
class Why(StrEnum):
    """Vì sao đóng, và chuyện lạ làm bot tự dừng. Mã dừng bot phải có chữ ở ``notify/texts.py``."""
    STOP_HIT = "EXEC_STOP_HIT"
    #: Giá đã qua mức SL trước khi đặt được SL.
    STOP_PASSED = "EXEC_STOP_PASSED"
    BY_HAND = "EXEC_BY_HAND"
    UNKNOWN = "EXEC_UNKNOWN"
    NO_STOP = "EXEC_NO_STOP"
    STOP_LOST = "EXEC_STOP_LOST"
    STOP_STUCK = "EXEC_STOP_STUCK"
    FOREIGN = "EXEC_FOREIGN"
    LATE_ENTRY = "EXEC_LATE_ENTRY"
    UNEXPLAINED = "EXEC_UNEXPLAINED"
    LIQUIDATED = "EXEC_LIQUIDATED"
    #: ``reversal-1``: một nến H4 đã đóng về tới đường trung bình.
    AT_MIDDLE = "EXEC_AT_MIDDLE"
    #: Hết giờ giữ của luật; người dùng (hoặc hệ thống) dừng khẩn (DEC-83).
    TIME_UP = "EXEC_TIME_UP"
    HALT = "EXEC_HALT"


#: Mã lệnh sàn đặt khi tự đóng vị thế của người dùng (Order Update, đọc 2026-12-24).
FORCED = ("autoclose-", "adl_autoclose")


@dataclass(frozen=True)
class Opened:
    """``ok``: đã khớp và thấy SL trên sàn. Không thì ``reason`` nói vì sao; lệnh có thể vẫn đang
    được xử lý ở các nhịp sau."""
    ok: bool
    reason: str | None = None


@dataclass(frozen=True)
class _Live:
    """SL của bot đang chờ trên sàn; ``n = 0``: SL đang hoặc đã chạm."""
    n: int
    price: Decimal
    whole: bool  # loại đóng hết vị thế


FIRED = _Live(0, Decimal(0), False)


@dataclass
class _Seen:
    """Thứ chỉ cần nhớ giữa các nhịp; mất khi khởi động lại cũng không sao."""
    empty_since: float | None = None
    firing_since: float | None = None
    odd: int = 0
    late_list: int = 0
    #: Lệnh đóng thứ mấy → số lệnh trên sàn; ``None`` = chắc chắn không có. Thiếu = chưa rõ.
    closes: dict[int, int | None] = field(default_factory=dict)
    #: Mọi SL của bot thấy ở lần đọc vừa rồi, chặt nhất trước.
    live: list[_Live] = field(default_factory=list)
    shift_at: float = 0.0
    shift_wait: float = SHIFT_AGAIN
    done_since: float | None = None


def _code(text: str) -> str:
    """Chữ bất kỳ của sàn → mã lý do hợp lệ. Không được hỏng: có thể đang giữa lúc bảo vệ lệnh."""
    code = re.sub(r"[^A-Z0-9_]", "_", text.upper())[:60]
    return code if re.match(r"[A-Z][A-Z0-9_]", code) else f"X_{code}"


class Keeper:
    def __init__(self, desk: DemoDesk, store: ExecutionStore, *,
                 may_open: Callable[[str], bool], clock: Clock = utcnow,
                 mono: Callable[[], float] = time.monotonic,
                 pause: Callable[[float], Any] = time.sleep,
                 symbols: Sequence[str] = PREFER,
                 halted: Callable[[], bool] = lambda: False,
                 after: Callable[[], Any] = lambda: None) -> None:
        """``may_open``: mọi cổng chặn lệnh mới (Safety, tin, giá...), hỏi ngay trước khi gửi.
        ``halted``: đang dừng khẩn thì đóng lệnh đang giữ. ``after``: việc làm sau mỗi nhịp, trong
        cùng luồng."""
        self._desk, self._store, self._may_open = desk, store, may_open
        self._clock, self._mono, self._pause = clock, mono, pause
        self._symbols, self._halted, self.after = tuple(symbols), halted, after
        self._lock = threading.RLock()
        self._loaded = False
        self._trade: Trade | None = None
        self._seen = _Seen()
        self._pending: deque[tuple[TradeEvent, SafetyState | None]] = deque()
        self._stranger = 0
        #: Lần đọc gần nhất hỏng vì gì; ``None`` = đọc được.
        self.problem: str | None = None
        #: Lần đọc sàn trọn vẹn gần nhất.
        self.read_at: datetime | None = None
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def trade(self) -> Trade | None:
        return self._trade

    # --- vào lệnh -------------------------------------------------------------------------------

    def open(self, plan: OrderPlan) -> Opened:
        """Vào lệnh và đặt SL. Mọi lý do từ chối đều là **trước** khi gửi gì lên sàn, trừ cài đặt
        đòn bẩy."""
        with self._lock:
            try:
                why = self._cannot_open(plan)
            except (GatewayError, BadData, RulesError) as e:
                why = f"EXCHANGE_{_problem(e)}"
            except SQLAlchemyError:
                why = "DB"
            if why is not None:
                return Opened(False, _code(why))
            first = TradeEvent(event_id=new_id("tr"), trade_id=plan.trade_id, step=Step.SEND,
                               at=self._clock(), plan=plan)
            try:
                self._store.begin(first)
            except TradeOpenError:
                return Opened(False, "TRADE_OPEN")
            except SQLAlchemyError:
                self._loaded = False  # có thể đã ghi mà mất câu trả lời: đọc lại, không gửi
                return Opened(False, "DB")
            t = self._trade = Trade(plan, stop=plan.stop)
            self._seen = _Seen()
            if self._clock() >= plan.valid_until or not self._may_open(plan.symbol):
                self._note(t, Step.NOT_FILLED, reason="TOO_LATE")  # ghi sổ quá lâu
            else:
                try:
                    self._enter(t)
                except (GatewayError, BadData) as e:  # các nhịp sau làm tiếp
                    self._failed(_problem(e))
            self._flush()
            if t.end is not None:
                return Opened(False, t.end.reason)
            return Opened(True) if t.safe else Opened(False, t.must_close or "PENDING")

    def _cannot_open(self, p: OrderPlan) -> str | None:
        self._load()
        if self._trade is not None and self._trade.end is None:
            return "TRADE_OPEN"
        if not self._flush():
            return "DB"
        d = self._desk
        d.ready()
        if not d.clock_close:
            return "CLOCK"
        if p.symbol not in self._symbols:
            return "SYMBOL"
        r = d.rules(p.symbol)
        step = max(r.step_size, r.market_step_size)
        if r.problem or p.qty % step or p.stop % r.tick_size \
                or not max(r.min_qty, r.market_min_qty) <= p.qty <= min(r.max_qty,
                                                                        r.market_max_qty):
            return "RULES"
        if not d.one_way():
            return "ACCOUNT_MODE"
        if d.held():
            return "POSITION_EXISTS"
        if any(d.waiting_orders(s) for s in self._symbols):
            return "ORDERS_EXIST"
        if not d.set_up(p.symbol, p.leverage):
            return "SETUP"
        price, way = d.mark(p.symbol), p.side.sign
        if not way * p.stop < way * price <= way * p.worst_price:
            return "PRICE"
        if p.qty * price < r.min_notional:
            return "RULES"
        if self._clock() >= p.valid_until:
            return "TOO_LATE"
        return None if self._may_open(p.symbol) else "BLOCKED"

    def _enter(self, t: Trade) -> None:
        p = t.plan
        try:
            got = self._desk.orders.market(p.symbol, _way(p.side), p.qty, t.entry_id,
                                           reduce_only=False)
        except OutcomeUnknownError as e:
            self._ask_entry(t, e)
        except GatewayError as e:  # mọi lỗi còn lại đều chắc chắn là không có lệnh
            self._note(t, Step.NOT_FILLED, reason=_code(e.code))
        else:
            self._entered(t, got)
        if t.filled is not None and t.end is None:
            self._protect(t, look=False)
            if t.must_close:
                self._close(t)

    def _ask_entry(self, t: Trade, e: OutcomeUnknownError) -> None:
        """Hỏi tới khi chắc. Vẫn chưa rõ thì để nguyên, nhịp sau hỏi tiếp."""
        try:
            got = confirm(e, lambda: self._desk.orders.order(t.plan.symbol, t.entry_id),
                          now_ms=self._desk.clock.timestamp_ms, pause=self._pause,
                          give_up_ms=ASK_MS)
        except OutcomeUnknownError:
            return
        if got is None:
            self._note(t, Step.NOT_FILLED, reason="NOT_RECEIVED")
        else:
            self._entered(t, got)

    def _entered(self, t: Trade, got: OrderState) -> None:
        end = self._mono() + 2
        while not got.done and got.filled == 0 and self._mono() < end:
            self._pause(0.1)
            try:
                got = self._desk.orders.order(t.plan.symbol, t.entry_id) or got
            except GatewayError:
                break
        if got.filled > 0:
            # Khớp một phần cũng vậy: SL loại đóng-hết che cả phần khớp thêm sau đó.
            self._note(t, Step.FILLED, order_id=got.order_id, qty=got.filled,
                       at_ms=got.updated_ms)
        elif got.done:
            self._note(t, Step.NOT_FILLED, reason=_code(got.status))

    # --- từng nhịp ------------------------------------------------------------------------------

    def keep(self) -> float:
        """Một nhịp. Trả số giây tới nhịp sau."""
        with self._lock:
            try:
                self._load()
                self._desk.ready()
                t = self._trade
                if t is None or t.end is not None:
                    self._idle(t)
                else:
                    self._advance(t)
                self.problem, self.read_at = None, self._clock()
            except (GatewayError, BadData) as e:
                self._failed(_problem(e))
            except SQLAlchemyError:
                self._failed("DB")
            self._flush()
            t = self._trade
            open_ = t is not None and t.end is None
            waiting = (self._seen.empty_since, self._seen.firing_since) != (None, None)
            return SOON if self._pending or (open_ and (waiting or not t.safe)) else EVERY

    def _failed(self, code: str) -> None:
        if code != self.problem:
            log.warning("phần giữ lệnh chưa đọc được", extra={"error": code})
            if code == "IP_BANNED":  # 418: dừng khẩn, SL trên sàn vẫn còn
                try:
                    self._store.stop_bot(SafetyState.HALTED, code, self._clock())
                except SQLAlchemyError:
                    return  # nhịp sau thử lại
        self.problem = code
        if code == LATE_CLOCK:  # máy vừa ngủ dậy: số đo giờ cũ không còn đúng
            self._desk.clock.sample = None

    def _advance(self, t: Trade) -> None:
        if t.filled is None:
            # Tiến trình trước chết lúc nào không rõ: coi như lệnh vừa gửi xong.
            self._ask_entry(t, OutcomeUnknownError("UNRESOLVED", expires_ms=None))
            if t.filled is None:
                return
        if t.must_close is None:
            self._watch(t)
        if t.must_close is not None and t.end is None:
            self._close(t)

    def _idle(self, t: Trade | None) -> None:
        held = self._desk.held()
        if t is not None:
            if t.end is not None and t.end.step is Step.NOT_FILLED and held.get(t.plan.symbol) \
                    and self._clock() - t.end.at <= LATE:
                got = self._desk.orders.order(t.plan.symbol, t.entry_id)
                if got is not None and got.filled > 0:
                    self._entered(t, got)
                    self._give_up(t, Why.LATE_ENTRY)
                    self._close(t)
                    return
            self._clean(t)
        self._stranger = self._stranger + 1 if held else 0
        if self._stranger == 2:  # một lần có thể chỉ do sàn báo trễ
            try:
                self._store.stop_bot(SafetyState.PAUSED, Why.FOREIGN.value, self._clock())
            except SQLAlchemyError:
                self._stranger = 1
                raise

    def _watch(self, t: Trade) -> None:
        held, c = self._held(t), None
        if held != t.filled:
            c = self._count(t)
            if c is not None and c.done(held):
                self._finish(t, c)
                return
        if held <= 0:
            self._empty(t)
            return
        self._seen.empty_since = None
        if (why := self._leave(t)) is not None:
            self._note(t, Step.MUST_CLOSE, reason=why.value)
            return
        sl = self._stop_now(t)
        if sl is None:
            if t.seen_live and StopNote.LIVE not in t.stops.values():
                # Đóng vị thế thì sàn tự bỏ SL: danh sách vị thế trễ trông giống hệt mất SL.
                c = c or self._count(t)
                if c is not None and c.mine == 0 and self._seen.late_list < 3:
                    self._seen.late_list += 1
                    return
                self._incident(t, Why.STOP_LOST)
            self._protect(t, look=False)
            return
        self._seen.late_list = 0
        if sl is FIRED:
            now = self._mono()
            if self._seen.firing_since is None:
                self._seen.firing_since = now
            if now - self._seen.firing_since > FIRING:
                self._give_up(t, Why.STOP_STUCK)
            return
        self._seen.firing_since = None
        self._live(t, sl.n)
        if t.plan.side.sign * (t.stop - sl.price) > 0:
            self._shift(t)
        else:
            self._drop_others(t, sl.n)
        self._seen.odd = self._seen.odd + 1 if held != (c.entry if c else t.filled) else 0
        if self._seen.odd >= 2:  # có người thêm hoặc bớt vị thế của bot
            self._incident(t, Why.FOREIGN)

    def _leave(self, t: Trade) -> Why | None:
        if self._halted():
            return Why.HALT
        until = t.plan.exit_at
        return Why.TIME_UP if until is not None and self._clock() >= until else None

    def _empty(self, t: Trade) -> None:
        """Sàn nói không còn vị thế nhưng chưa có lần khớp nào giải thích."""
        now = self._mono()
        if self._seen.empty_since is None:
            self._seen.empty_since = now
        if now - self._seen.empty_since > UNEXPLAINED:
            self._incident(t, Why.UNEXPLAINED)  # SL còn sót: ``_idle`` dọn
            self._note(t, Step.CLOSED, reason=Why.UNEXPLAINED.value)

    # --- SL -------------------------------------------------------------------------------------

    def _stop_now(self, t: Trade) -> _Live | None:
        """SL chặt nhất đang chờ · ``FIRED`` = SL đang hoặc đã chạm · ``None`` = không có SL nào."""
        p = t.plan
        live = [_Live(n, s.trigger, s.close_position) for s in self._desk.stops(p.symbol)[0]
                if (n := t.own_stop(s.client_id)) is not None and self._covers(t, s)]
        live.sort(key=lambda x: (p.side.sign * x.price, x.n), reverse=True)
        self._seen.live = live
        if live:
            return live[0]
        for n, note in sorted(t.stops.items(), reverse=True):
            if note is StopNote.GONE:
                continue
            s = self._desk.orders.stop_state(t.stop_id(n))
            if s is None or s.gone:
                self._note(t, Step.STOP_GONE, n=n, reason=_code(s.status if s else "NOT_FOUND"))
            elif not s.waiting:
                return FIRED
            elif self._covers(t, s):  # danh sách báo trễ
                self._seen.live = [_Live(n, s.trigger, s.close_position)]
                return self._seen.live[0]
        return None

    @staticmethod
    def _covers(t: Trade, s: StopState) -> bool:
        """Che đủ phần của bot, ở mức SL lúc vào hoặc chặt hơn (đã dời)."""
        p = t.plan
        return s.waiting and s.kind == "STOP_MARKET" and s.side == _way(p.side, closing=True) \
            and p.side.sign * (s.trigger - p.stop) >= 0 and (s.close_position or (
                s.reduce_only and t.filled is not None and s.qty >= t.filled))

    def _live(self, t: Trade, n: int) -> None:
        if t.stops.get(n) is not StopNote.LIVE:
            self._note(t, Step.STOP_LIVE, n=n)

    def _protect(self, t: Trade, *, look: bool) -> None:
        """Đặt SL và **đọc lại** thấy nó trên sàn, trong ``STOP_DEADLINE``. Không được → đóng."""
        p, end, why = t.plan, self._mono() + STOP_DEADLINE, Why.NO_STOP
        qty: Decimal | None = None
        while self._mono() < end:
            try:
                if look and (sl := self._stop_now(t)) is not None:
                    if sl is not FIRED:
                        self._live(t, sl.n)
                    return
                look, n = True, t.next_stop
                self._note(t, Step.STOP_SEND, n=n, price=t.stop, qty=qty)
                try:
                    self._desk.orders.stop(p.symbol, _way(p.side, closing=True), t.stop,
                                           t.stop_id(n), qty=qty)
                except OutcomeUnknownError:
                    pass  # vòng sau tìm nó; không thấy thì đặt cái mới, thừa SL không hại gì
                except OrderRejectedError as e:
                    if e.code == "WOULD_TRIGGER_NOW":
                        why = Why.STOP_PASSED
                        break
                    if e.code == "CLOSE_STOP_EXISTS":
                        # SL trước của bot thì vòng sau thấy; của người khác thì đặt thêm một SL
                        # đúng khối lượng của bot (sàn cho phép, thử thật 2026-12-24).
                        qty = t.filled
                    elif e.code == LATE_CLOCK:
                        raise  # đo lại giờ rồi đặt lại
                    elif e.code not in ("NO_POSITION", "DUPLICATED_ID"):
                        log.warning("sàn từ chối SL", extra={"error": e.code})
                        break
                else:
                    if self._read_back(t, n, end):
                        return
            except (GatewayError, BadData) as e:
                self._reclock(e)
            self._pause(0.2)
        self._give_up(t, why)

    def move_stop(self, price: Decimal) -> bool:
        """Dời SL tới ``price`` (đã tròn bước giá). Chỉ theo hướng có lợi; việc đặt trên sàn làm ở
        nhịp sau, SL cũ còn đó tới khi thấy SL mới. ``False`` = không có gì để dời."""
        with self._lock:
            t = self._trade
            if t is None or t.end is not None or t.filled is None or t.must_close is not None \
                    or t.plan.side.sign * (price - t.stop) <= 0:
                return False
            self._note(t, Step.STOP_MOVE, price=price)
            self._seen.shift_at, self._seen.shift_wait = 0.0, SHIFT_AGAIN
            self._flush()
            return True

    def _shift(self, t: Trade) -> None:
        """Đặt SL mới **trước**, thấy nó trên sàn rồi mới bỏ SL cũ: hỏng giữa chừng vẫn còn SL."""
        seen, now = self._seen, self._mono()
        if now < seen.shift_at:
            return
        seen.shift_at, seen.shift_wait = now + seen.shift_wait, min(seen.shift_wait * 2, SHIFT_MAX)
        p, n = t.plan, t.next_stop
        # Sàn chỉ cho một SL đóng-hết mỗi chiều: đã có thì cái mới đặt theo khối lượng.
        qty = t.filled if any(x.whole for x in seen.live) else None
        self._note(t, Step.STOP_SEND, n=n, price=t.stop, qty=qty)
        try:
            self._desk.orders.stop(p.symbol, _way(p.side, closing=True), t.stop, t.stop_id(n),
                                   qty=qty)
        except OutcomeUnknownError:
            return  # nhịp sau thấy nó trên sàn, hoặc đặt cái khác
        except OrderRejectedError as e:
            if e.code == "WOULD_TRIGGER_NOW":  # giá đã qua mức mới: ra luôn
                self._note(t, Step.MUST_CLOSE, reason=Why.STOP_PASSED.value)
                return
            if e.code == LATE_CLOCK:
                raise
            log.warning("sàn từ chối dời SL, giữ SL cũ", extra={"error": e.code})
            return
        self._read_back(t, n, self._mono() + STOP_DEADLINE)
        if t.stops.get(n) is StopNote.LIVE:
            self._drop_others(t, n)

    def _drop_others(self, t: Trade, keep: int) -> None:
        for x in self._seen.live:
            if x.n != keep:
                self._desk.orders.cancel_stop(t.stop_id(x.n))
                self._note(t, Step.STOP_GONE, n=x.n, reason="REPLACED")
        self._seen.live = [x for x in self._seen.live if x.n == keep]

    def _read_back(self, t: Trade, n: int, end: float) -> bool:
        while self._mono() < end:
            s = self._desk.orders.stop_state(t.stop_id(n))
            if s is not None and s.waiting:
                self._live(t, n)
                return True
            if s is not None:
                return not s.gone  # đã chạm: nhịp sau xem tiếp
            self._pause(0.2)
        return False

    # --- đóng -----------------------------------------------------------------------------------

    def close(self, reason: str) -> bool:
        """Đóng lệnh đang giữ. ``False`` = không có lệnh nào, hoặc **chưa đóng xong**: ý định đã ghi
        sổ, các nhịp sau làm tiếp. Lệnh vào còn chưa rõ thì khớp ra là đóng ngay."""
        with self._lock:
            t = self._trade
            if t is None or t.end is not None:
                return False
            if t.must_close is None:
                self._note(t, Step.MUST_CLOSE, reason=reason)
            try:
                self._desk.ready()
                self._advance(t)
            except (GatewayError, BadData) as e:
                self._failed(_problem(e))
            self._flush()
            return t.end is not None

    def _close(self, t: Trade) -> None:
        """Đóng phần của bot tới khi sàn xác nhận. SL giữ nguyên trong lúc đóng. Lệnh đóng luôn là
        chỉ-giảm nên gửi thừa cũng không mở thêm hay đảo chiều."""
        end, refused = self._mono() + CLOSE_BUDGET, 0
        while t.end is None:
            try:
                held = self._held(t)
                try:
                    c = self._count(t)
                except (GatewayError, BadData):
                    c = None
                if c is not None and c.done(held):
                    self._finish(t, c)
                    return
                left = min(held, c.mine if c is not None else t.filled or held)
                if left > 0:
                    self._send_close(t, left)
                elif held <= 0:
                    self._empty(t)
            except IpBannedError:
                raise
            except (GatewayError, BadData) as e:
                self._reclock(e)
                if isinstance(e, OrderRejectedError):
                    refused += 1  # lần đầu có thể chỉ do sàn báo vị thế trễ
                    if refused == 2 and e.code == "REDUCE_ONLY_REJECTED":
                        self._quiet(lambda: self._clean(t))  # vướng SL đang chờ
                if self._mono() >= end:
                    raise
            if t.end is not None or self._mono() >= end:
                return
            self._pause(0.5 if refused < 4 else 5.0)

    def _send_close(self, t: Trade, qty: Decimal) -> None:
        p, o, n = t.plan, self._desk.orders, t.closes + 1
        self._note(t, Step.CLOSE_SEND, n=n, qty=qty)
        try:
            got = o.market(p.symbol, _way(p.side, closing=True), qty, t.close_id(n),
                           reduce_only=True)
        except OutcomeUnknownError as e:
            got = confirm(e, lambda: o.order(p.symbol, t.close_id(n)),
                          now_ms=self._desk.clock.timestamp_ms, pause=self._pause,
                          give_up_ms=10_000)
        except GatewayError:
            self._seen.closes[n] = None
            raise
        self._seen.closes[n] = got.order_id if got is not None else None

    def _finish(self, t: Trade, c: Count) -> None:
        self._clean(t)  # SL sót lại sẽ đóng nhầm lệnh sau; lỗi thì nhịp sau làm lại
        now, seen = self._mono(), self._seen
        seen.done_since = seen.done_since if seen.done_since is not None else now
        why = self._who_closed(t, c, late=now - seen.done_since > WHO_BUDGET)
        if why is None:
            return
        if why == Why.LIQUIDATED:
            self._incident(t, Why.LIQUIDATED, SafetyState.HALTED)
        ready, funding = self._funding(t, c)
        if ready:
            self._note(t, Step.CLOSED, reason=why, entry=c.entry_price, price=c.exit_price,
                       qty=c.exit_qty, realized=c.realized, fee=c.fee, funding=funding)

    def _funding(self, t: Trade, c: Count) -> tuple[bool, Decimal | None]:
        """(đã chốt được chưa, funding). Chưa thì nhịp sau hỏi lại: vị thế đã hết, không vội."""
        hour = c.last_ms - c.last_ms % HOUR_MS
        if t.filled_ms <= hour and self._desk.clock.timestamp_ms() - hour < FUNDING_LAG_MS:
            return False, None
        try:
            return True, self._desk.funding(t.plan.symbol, t.filled_ms, c.last_ms)
        except IpBannedError:
            raise
        except (GatewayError, BadData):
            since = self._seen.done_since
            if since is not None and self._mono() - since > FUNDING_BUDGET:
                return True, None
            raise

    def _who_closed(self, t: Trade, c: Count, *, late: bool) -> str | None:
        """Ai đóng phần cuối. ``None`` = sàn chưa ghi xong, nhịp sau hỏi lại: lần khớp có thể tới
        trước số lệnh do SL sinh ra. ``late``: đã đợi đủ, phải kết luận bằng những gì đang có."""
        o, last, sure, fired, states = self._desk.orders, c.last_order, True, False, []
        # Cộng một: SL cuối có thể đã gửi mà sổ chưa kịp ghi lúc máy sập.
        for n in range(1, t.next_stop + 1):
            s = o.stop_state(t.stop_id(n))
            states.append(s.status if s is not None else "NOT_FOUND")
            if s is None:
                sure = sure and t.stops.get(n) is not StopNote.LIVE
            elif s.fired_order is not None:
                if s.fired_order == last:
                    return Why.STOP_HIT.value
            elif not s.gone:
                sure, fired = False, fired or not s.waiting
        got = o.order_by_id(t.plan.symbol, last) if last else None
        if got is not None and got.client_id.startswith(f"{t.tag}-c"):
            return t.must_close or Why.UNKNOWN.value
        if got is not None and got.client_id.startswith(FORCED):
            return Why.LIQUIDATED.value
        why = Why.UNKNOWN if got is None or fired else Why.BY_HAND
        wait = (got is None or not sure) and not late
        log.info("không phải bot đóng, cũng chưa thấy SL nào đóng", extra={
            "stops": states, "closed_by": got.client_id if got is not None else None,
            "reason": None if wait else why.value})
        return None if wait else why.value

    def _clean(self, t: Trade) -> None:
        """Hủy mọi SL của lệnh này còn trên sàn; không đụng lệnh của người khác."""
        for _ in range(5):
            left = [s.client_id for s in self._desk.stops(t.plan.symbol)[0]
                    if s.waiting and t.own_stop(s.client_id) is not None]
            if not left:
                return
            for cid in left:
                self._desk.orders.cancel_stop(cid)
        raise BadData("openAlgoOrders")

    # --- đọc sàn --------------------------------------------------------------------------------

    def _held(self, t: Trade) -> Decimal:
        """Vị thế theo chiều của lệnh: âm là đã bị đảo chiều."""
        return t.plan.side.sign * self._desk.held().get(t.plan.symbol, Decimal(0))

    def _count(self, t: Trade) -> Count | None:
        if t.order_id is None or t.filled is None:
            return None
        known = self._seen.closes
        for n in range(max(1, t.closes - 19), t.closes + 1):  # sàn từ chối mãi thì có rất nhiều
            if n not in known and (got := self._desk.orders.order(t.plan.symbol, t.close_id(n))):
                known[n] = got.order_id
        return count(t.plan, t.order_id, t.filled, {i for i in known.values() if i is not None},
                     self._desk.fills(t.plan.symbol, t.filled_ms - FILL_SLACK_MS))

    def _reclock(self, e: Exception) -> None:
        if isinstance(e, ClockNotSyncedError) or _problem(e) == LATE_CLOCK:
            self._quiet(self._desk.read.sync_time)

    @staticmethod
    def _quiet(action: Callable[[], Any]) -> None:
        try:
            action()
        except (GatewayError, BadData):
            pass

    # --- sổ -------------------------------------------------------------------------------------

    def _load(self) -> None:
        if not self._loaded:
            events = self._store.latest()
            self._trade = Trade.replay(events) if events else None
            self._seen, self._loaded = _Seen(), True

    def _note(self, t: Trade, step: Step, *, safety: SafetyState | None = None,
              **fields: Any) -> None:
        """Nhớ ngay, ghi DB sau (``_flush``): lúc này có thể đang có vị thế chưa có SL."""
        e = TradeEvent(event_id=new_id("tr"), trade_id=t.plan.trade_id, step=step,
                       at=self._clock(), **fields)
        t.apply(e)
        self._pending.append((e, safety))

    def _incident(self, t: Trade, why: Why, state: SafetyState = SafetyState.PAUSED) -> None:
        if why.value not in t.incidents:
            log.error("chuyện lạ với lệnh của bot, dừng bot", extra={"reason": why.value})
            self._note(t, Step.INCIDENT, reason=why.value, safety=state)

    def _give_up(self, t: Trade, why: Why) -> None:
        self._note(t, Step.MUST_CLOSE, reason=why.value)
        if why is not Why.STOP_PASSED:
            self._incident(t, why)

    def _flush(self) -> bool:
        while self._pending:
            try:
                self._store.add(*self._pending[0])
            except SQLAlchemyError as e:
                log.error("chưa ghi được sổ lệnh", extra={"error_type": type(e).__name__})
                return False
            self._pending.popleft()
        return True

    # --- luồng ----------------------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            wait = SOON
            try:
                wait = self.keep()
            except Exception as e:  # noqa: BLE001 — lỗi code: nhịp sau thử lại, SL trên sàn vẫn còn
                log.error("phần giữ lệnh hỏng", extra={"error_type": type(e).__name__})
            try:
                self.after()
            except Exception as e:  # noqa: BLE001 — việc phụ hỏng không được làm dừng việc canh lệnh
                log.error("phần quyết lệnh hỏng", extra={"error_type": type(e).__name__})
            self._wake.wait(wait)
            self._wake.clear()

    def kick(self) -> None:
        """Làm nhịp kế ngay, không đợi (vừa bấm dừng khẩn)."""
        self._wake.set()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-keeper", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Chỉ ngừng canh. Vị thế và SL trên sàn giữ nguyên."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)


def _way(side: Side, *, closing: bool = False) -> Any:
    return "BUY" if (side is Side.LONG) is not closing else "SELL"


def _problem(e: Exception) -> str:
    return e.code if isinstance(e, GatewayError) else f"BAD_DATA_{e}"
