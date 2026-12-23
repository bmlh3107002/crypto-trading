"""Sổ rủi ro (LED-01, LED-02): chỉ thêm. Mọi số đang dùng đều tính lại từ các dòng sổ, không giữ bản
nào trong bộ nhớ, nên máy sập rồi mở lại vẫn ra đúng số.

Mỗi lần ghi chạy trong **một** transaction dưới khóa riêng của sổ: đọc sổ, xét mức, rồi mới ghi. Hai
lệnh xin chỗ cùng lúc không thể cùng vượt mức.

Vài trăm dòng mỗi năm nên đọc cả sổ mỗi lần; cộng bằng ``Decimal`` ở đây thay vì ``SUM`` của DB.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from enum import StrEnum, unique

from sqlalchemy import Connection, insert, select

from crypto_trading.common.enums import SafetyState, Side, TradingMode
from crypto_trading.common.ids import new_id
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.contracts.records import SafetyTransition
from crypto_trading.contracts.risk_ledger import (
    LedgerEvent,
    LedgerKind,
    LedgerTrade,
    LossLock,
    RiskBudget,
)
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.risk import budget as rules
from crypto_trading.risk import policy
from crypto_trading.storage.repository import SqlRepository, _row
from crypto_trading.storage.schema import risk_ledger, risk_profiles

_LOCK_LEDGER = 7_201_003
#: Vốn giả lập và số dư của sàn không được trộn vào một sổ. Testnet và lệnh thật: GĐ9.
MODE = TradingMode.PAPER
DAY_STOP, WEEK_STOP = "DAILY_LOSS_LIMIT", "WEEKLY_LOSS_LIMIT"
DAY_FULL, WEEK_FULL = "DAILY_LOSS_NO_ROOM", "WEEKLY_LOSS_NO_ROOM"


@unique
class LedgerRefusal(StrEnum):
    NO_PROFILE = "NO_PROFILE"
    LOSS_LOCK = "LOSS_LOCK"  # đã chạm mức lỗ ngày / tuần
    OVER_BUDGET = "OVER_BUDGET"


class LedgerConflict(RuntimeError):
    """Việc yêu cầu trái với sổ (mã lạ, đã trả chỗ rồi, cùng mã khác số). Không ghi gì."""


class RiskLedger:
    def __init__(self, repo: SqlRepository, *, clock: Clock = utcnow) -> None:
        self._repo = repo
        self._clock = clock

    # --- đọc ----------------------------------------------------------------------------------

    def budget(self) -> RiskBudget | None:
        """``None`` = chưa có hồ sơ rủi ro → không được vào lệnh."""
        with self._repo.engine.connect() as conn:
            return rules.budget(self._profiles(conn), self._events(conn), self._clock())

    def loss_lock(self) -> LossLock | None:
        got = self.budget()
        return got.lock if got else None

    def events(self) -> list[LedgerEvent]:
        """Theo thứ tự ghi."""
        with self._repo.engine.connect() as conn:
            return self._events(conn)

    def trades(self, limit: int = 20) -> list[LedgerTrade]:
        """Lệnh còn giữ chỗ đứng trước (luôn đủ), rồi tới lệnh đã xong, mới → cũ."""
        events = self.events()
        starts = {e.trade_id: e for e in events if e.kind is LedgerKind.RESERVE}

        def row(s: LedgerEvent, **end) -> LedgerTrade:
            return LedgerTrade(trade_id=s.trade_id, symbol=s.symbol, side=s.side, risk=s.risk,
                               opened_at=s.at, **end)
        done = [e for e in reversed(events)
                if e.kind in (LedgerKind.RELEASE, LedgerKind.CLOSE)][:limit]
        return [row(s) for s in reversed(rules.held(events).values())] + [
            row(starts[e.trade_id], ended_at=e.at, pnl=e.pnl, released=e.reason) for e in done]

    # --- ghi ----------------------------------------------------------------------------------

    def reserve(self, trade_id: str, symbol: str, side: Side, risk: Decimal,
                also: Callable[[Connection, LedgerEvent], None] | None = None
                ) -> LedgerEvent | LedgerRefusal:
        """Giữ chỗ **trước** khi gửi lệnh. Gọi lại với đúng mã và số cũ khi lệnh còn mở → trả dòng
        đã ghi, không giữ hai lần.

        ``also`` ghi thêm trong **cùng** transaction, chỉ khi vừa giữ chỗ; ném lỗi → không giữ."""
        risk = rules.round_up(risk)
        with self._write() as (conn, events):
            for e in events:
                if e.trade_id == trade_id:
                    if (e.kind, e.symbol, e.side, e.risk) != (LedgerKind.RESERVE, symbol, side,
                                                              risk) or self._end(events, trade_id):
                        raise LedgerConflict("lệnh này đã có trong sổ với số khác, hoặc đã xong")
                    return e
            profiles = self._profiles(conn)
            now = rules.budget(profiles, events, self._clock())
            if now is None:
                return LedgerRefusal.NO_PROFILE
            if now.lock:
                return LedgerRefusal.LOSS_LOCK
            if risk > now.allowed:
                return LedgerRefusal.OVER_BUDGET
            e = self._add(conn, LedgerEvent(
                trade_id=trade_id, kind=LedgerKind.RESERVE, at=now.at, symbol=symbol, side=side,
                risk=risk, profile_version=profiles[-1].version))
            if also is not None:
                also(conn, e)
            return e

    def stop_if_no_room(self, trade_id: str, symbol: str, side: Side, need: Decimal) -> bool:
        """DEC-63: lệnh nhỏ nhất của sàn có thể lỗ ``need``, mà phần còn lại của ngày / tuần đã lỗ
        không đủ → ghi một dòng ``STOP`` và chuyển Safety ``PAUSED``, như khi chạm mức. Không phải
        do ngày / tuần (vốn quá nhỏ, còn lệnh đang mở) → không làm gì, trả ``False``."""
        need = rules.round_up(need)
        with self._write() as (conn, events):
            now = rules.budget(self._profiles(conn), events, self._clock())
            if now is None or now.lock or any(e.trade_id == trade_id for e in events):
                return False
            if not rules.period_too_small(now, need):
                return False
            day, week = rules.no_room(now.day, need), rules.no_room(now.week, need)
            self._pause(conn, self._add(conn, LedgerEvent(
                trade_id=trade_id, kind=LedgerKind.STOP, at=now.at, symbol=symbol, side=side,
                risk=need, day_stop=day, week_stop=week)))
            return True

    def release(self, trade_id: str, reason: str) -> LedgerEvent:
        """Lệnh **chưa từng khớp** (bị từ chối, hủy, hết hạn). Đã khớp dù một phần → ``close``."""
        return self._finish(trade_id, lambda e: e.kind is LedgerKind.RELEASE, dict(
            kind=LedgerKind.RELEASE, reason=reason))

    def close(self, trade_id: str, pnl: Decimal) -> LedgerEvent:
        """Vị thế đã đóng hết. ``pnl``: lãi lỗ ròng. Luôn ghi, kể cả khi lỗ hơn mức dự tính. Chạm
        mức lỗ ngày / tuần → Safety ``PAUSED`` **trong cùng transaction**: đã ghi khoản lỗ thì chắc
        chắn đã dừng, máy sập giữa chừng cũng vậy."""
        pnl = rules.round_down(pnl)
        return self._finish(trade_id, lambda e: e.pnl == pnl, dict(kind=LedgerKind.CLOSE, pnl=pnl))

    def _finish(self, trade_id: str, same: Callable[[LedgerEvent], bool],
                fields: dict) -> LedgerEvent:
        with self._write() as (conn, events):
            if (end := self._end(events, trade_id)) is not None:
                if same(end):
                    return end
                raise LedgerConflict("lệnh này đã xong với kết quả khác")
            start = rules.held(events).get(trade_id)
            if start is None:
                raise LedgerConflict("sổ không có lệnh này")
            e = LedgerEvent(trade_id=trade_id, symbol=start.symbol, side=start.side,
                            risk=start.risk, at=max(self._clock(), events[-1].at), **fields)
            after = rules.budget(self._profiles(conn), [*events, e], e.at)
            if e.pnl is not None and e.pnl < 0:
                e = e.model_copy(update={"day_stop": rules.hits(after.day),
                                         "week_stop": rules.hits(after.week)})
            self._add(conn, e)
            if e.day_stop or e.week_stop:
                self._pause(conn, e)
            return e

    # --- nội bộ -------------------------------------------------------------------------------

    @staticmethod
    def _end(events: list[LedgerEvent], trade_id: str) -> LedgerEvent | None:
        return next((e for e in events
                     if e.trade_id == trade_id and e.kind is not LedgerKind.RESERVE), None)

    @contextmanager
    def _write(self) -> Iterator[tuple[Connection, list[LedgerEvent]]]:
        with self._repo.engine.begin() as conn:
            self._repo._lock(conn, _LOCK_LEDGER)
            yield conn, self._events(conn)

    @staticmethod
    def _events(conn: Connection) -> list[LedgerEvent]:
        q = select(risk_ledger).where(risk_ledger.c.mode == MODE.value).order_by(risk_ledger.c.seq)
        return [LedgerEvent.model_validate(_row(r, drop=("seq", "mode")))
                for r in conn.execute(q).mappings()]

    @staticmethod
    def _profiles(conn: Connection) -> list[RiskProfile]:
        q = select(risk_profiles).order_by(risk_profiles.c.version)
        return [RiskProfile.model_validate(_row(r)) for r in conn.execute(q).mappings()]

    @staticmethod
    def _add(conn: Connection, e: LedgerEvent) -> LedgerEvent:
        conn.execute(insert(risk_ledger).values(mode=MODE.value, **e.model_dump()))
        return e

    def _pause(self, conn: Connection, e: LedgerEvent) -> None:
        last_id, state = self._repo.safety_tail(conn)
        if state is not SafetyState.ACTIVE:
            return  # đang dừng sẵn; mở lại cũng phải bấm tay và phải chờ hết kỳ
        week, day = (WEEK_FULL, DAY_FULL) if e.kind is LedgerKind.STOP else (WEEK_STOP, DAY_STOP)
        self._repo.add_safety(conn, SafetyTransition(
            transition_id=new_id("st"), prev_transition_id=last_id, from_state=state,
            to_state=SafetyState.PAUSED, reason_code=week if e.week_stop else day,
            trigger_source="risk-ledger", actor="system", at=e.at, policy_version=policy.VERSION))
