"""Kho lệnh bot tự đặt trên sàn demo (EXE-03): chỉ thêm. Mỗi lúc nhiều nhất một lệnh chưa xong
(DEC-42), nên lệnh cần đọc luôn là lệnh ghi sau cùng."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Connection, insert, select
from sqlalchemy.exc import IntegrityError

from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.common.ids import new_id
from crypto_trading.contracts.execution import ENDS, Step, TradeEvent
from crypto_trading.contracts.records import SafetyTransition
from crypto_trading.risk import policy
from crypto_trading.storage.repository import SqlRepository, _row
from crypto_trading.storage.schema import demo_trade_log as t

_LOCK_TRADES = 7_201_004
_KEYS = frozenset({"event_id", "trade_id", "step", "at"})


class TradeOpenError(RuntimeError):
    """Còn lệnh chưa xong, hoặc mã lệnh này đã dùng. Không ghi gì, không được gửi lệnh."""


class ExecutionStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._repo = repo

    def latest(self) -> list[TradeEvent]:
        """Mọi việc của lệnh ghi sau cùng, theo thứ tự; rỗng khi chưa có lệnh nào."""
        with self._repo.engine.connect() as conn:
            return self._latest(conn)

    def events(self, trade_id: str) -> list[TradeEvent]:
        with self._repo.engine.connect() as conn:
            return self._events(conn, trade_id)

    def closed(self, source: str) -> int:
        """Số lệnh của một nguồn đã vào và đã đóng."""
        with self._repo.engine.connect() as conn:
            rows = conn.execute(select(t.c.trade_id, t.c.step, t.c.body).where(
                t.c.step.in_((Step.SEND.value, Step.CLOSED.value)))).all()
        mine = {r.trade_id for r in rows
                if r.step == Step.SEND.value and r.body["plan"]["source"] == source}
        return sum(r.step == Step.CLOSED.value and r.trade_id in mine for r in rows)

    def history(self) -> list[list[TradeEvent]]:
        """Mọi lệnh, cũ → mới; mỗi lệnh đủ các việc theo thứ tự. Vài chục lệnh mỗi tháng nên đọc cả
        bảng."""
        out: dict[str, list[TradeEvent]] = {}
        with self._repo.engine.connect() as conn:
            for r in conn.execute(select(t).order_by(t.c.seq)).mappings():
                row = _row(r, drop=("seq", "env"))
                out.setdefault(row["trade_id"], []).append(
                    TradeEvent.model_validate(row.pop("body") | row))
        return list(out.values())

    def begin(self, e: TradeEvent) -> None:
        """Ghi ``SEND``. Phải xong rồi mới được gửi lệnh vào."""
        if e.step is not Step.SEND:
            raise ValueError("chỉ dành cho SEND")
        with self._repo.engine.begin() as conn:
            self._repo._lock(conn, _LOCK_TRADES)
            last = self._latest(conn)
            if last and last[-1].step not in ENDS:
                raise TradeOpenError("còn lệnh chưa xong")
            try:
                self._insert(conn, e)
            except IntegrityError as err:
                raise TradeOpenError("mã lệnh đã dùng") from err

    def add(self, e: TradeEvent, safety: SafetyState | None = None) -> None:
        """Ghi một việc; ``safety`` thì dừng bot trong **cùng** transaction. Gọi lại với cùng
        ``event_id`` (lần trước ghi được mà mất câu trả lời) → không ghi hai lần."""
        with self._repo.engine.begin() as conn:
            self._repo._lock(conn, _LOCK_TRADES)
            if conn.execute(select(t.c.seq).where(t.c.event_id == e.event_id)).first():
                return
            self._insert(conn, e)
            if safety is not None and e.reason is not None:
                self._stop(conn, safety, e.reason, e.at)

    def stop_bot(self, state: SafetyState, reason: str, at: datetime) -> None:
        """Dừng bot vì chuyện không thuộc lệnh nào của bot."""
        with self._repo.engine.begin() as conn:
            self._stop(conn, state, reason, at)

    # --- nội bộ -------------------------------------------------------------------------------

    def _stop(self, conn: Connection, to: SafetyState, reason: str, at: datetime) -> None:
        last_id, now = self._repo.safety_tail(conn)
        if now is to or now is SafetyState.HALTED:  # không hạ dừng khẩn xuống tạm dừng
            return
        self._repo.add_safety(conn, SafetyTransition(
            transition_id=new_id("st"), prev_transition_id=last_id, from_state=now, to_state=to,
            reason_code=reason, trigger_source="execution", actor="system", at=at,
            policy_version=policy.VERSION))

    @staticmethod
    def _insert(conn: Connection, e: TradeEvent) -> None:
        conn.execute(insert(t).values(
            event_id=e.event_id, env=BinanceEnv.TESTNET.value, trade_id=e.trade_id,
            step=e.step.value, at=e.at,
            body=e.model_dump(mode="json", exclude=set(_KEYS), exclude_none=True)))

    def _latest(self, conn: Connection) -> list[TradeEvent]:
        last = conn.execute(select(t.c.trade_id).where(t.c.step == Step.SEND.value)
                            .order_by(t.c.seq.desc()).limit(1)).scalar()
        return self._events(conn, last) if last else []

    @staticmethod
    def _events(conn: Connection, trade_id: str) -> list[TradeEvent]:
        q = select(t).where(t.c.trade_id == trade_id).order_by(t.c.seq)
        rows = [_row(r, drop=("seq", "env")) for r in conn.execute(q).mappings()]
        return [TradeEvent.model_validate(r.pop("body") | r) for r in rows]
