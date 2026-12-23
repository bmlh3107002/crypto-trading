"""Những gì luồng cảnh báo đọc từ DB (NTF-02). Chỉ đọc, chỉ PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import ensure_utc
from crypto_trading.contracts.records import SafetyTransition
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.storage.block_log import START, LogRow
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import (
    entry_block_log,
    event_log,
    job_log,
    safety_transitions,
    source_checks,
    spread_minutes,
    symbol_rules,
)


@dataclass(frozen=True)
class SafetyRow:
    """``previous_at``: lúc vào trạng thái vừa rời khỏi; ``None`` = chưa từng ghi."""
    seq: int
    change: SafetyTransition
    previous_at: datetime | None


@dataclass(frozen=True)
class RulesRow:
    """Một lần sàn đổi bộ lọc. ``old`` = ``None``: bản đầu tiên, không phải là đổi."""
    seq: int
    env: BinanceEnv
    symbol: str
    at: datetime
    old: SymbolRules | None
    new: SymbolRules


class AlertFacts:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def _mark(self, seq, at, since: datetime) -> int:
        """``seq`` ngay trước dòng đầu tiên từ ``since``. Xếp theo ``seq``, không theo giờ: giờ máy
        từng lùi lại thì dòng ghi sau vẫn được đọc."""
        first = func.min(seq).filter(at >= ensure_utc(since)) - 1
        with self._engine.connect() as conn:
            return conn.scalar(select(func.coalesce(first, func.max(seq), 0)))

    def safety_mark(self, since: datetime) -> int:
        return self._mark(safety_transitions.c.seq, safety_transitions.c.at, since)

    def safety_after(self, seq: int) -> list[SafetyRow]:
        c, prev = safety_transitions.c, safety_transitions.alias()
        q = (select(safety_transitions, prev.c.at.label("previous_at"))
             .join(prev, prev.c.transition_id == c.prev_transition_id, isouter=True)
             .where(c.seq > seq).order_by(c.seq))
        with self._engine.connect() as conn:
            return [SafetyRow(r.seq, SafetyTransition(
                transition_id=r.transition_id, prev_transition_id=r.prev_transition_id,
                from_state=r.from_state, to_state=r.to_state, reason_code=r.reason_code,
                trigger_source=r.trigger_source, actor=r.actor, at=ensure_utc(r.at),
                policy_version=r.policy_version),
                ensure_utc(r.previous_at) if r.previous_at is not None else None)
                for r in conn.execute(q)]

    def rules_mark(self, since: datetime) -> int:
        return self._mark(symbol_rules.c.seq, symbol_rules.c.available_at, since)

    def rules_after(self, seq: int) -> list[RulesRow]:
        c, old = symbol_rules.c, symbol_rules.alias()
        before = (select(old.c.rules).where(old.c.env == c.env, old.c.symbol == c.symbol,
                                            old.c.seq < c.seq)
                  .order_by(old.c.seq.desc()).limit(1).correlate(symbol_rules).scalar_subquery())
        q = (select(symbol_rules, before.label("old")).where(c.seq > seq).order_by(c.seq))
        with self._engine.connect() as conn:
            return [RulesRow(r.seq, BinanceEnv(r.env), r.symbol, ensure_utc(r.available_at),
                             SymbolRules.model_validate(r.old) if r.old is not None else None,
                             SymbolRules.model_validate(r.rules)) for r in conn.execute(q)]

    def starts(self, since: datetime, before: datetime) -> list[datetime]:
        """Các lần backend khởi động trong khoảng này."""
        c = entry_block_log.c
        q = select(c.at).where(c.kind == START, c.at >= ensure_utc(since),
                               c.at < ensure_utc(before)).order_by(c.at)
        with self._engine.connect() as conn:
            return [ensure_utc(t) for t in conn.scalars(q)]

    def blocks_since(self, since: datetime) -> list[LogRow]:
        """Nhật ký chặn từ ``since``, cũ → mới."""
        c = entry_block_log.c
        q = select(entry_block_log).where(c.at >= ensure_utc(since)).order_by(c.seq)
        with self._engine.connect() as conn:
            return [LogRow(r.log_id, ensure_utc(r.at), r.kind, r.reason, r.symbol, r.event,
                           ensure_utc(r.until) if r.until else None) for r in conn.execute(q)]

    def last_trace(self, before: datetime) -> datetime | None:
        """Lần ghi cuối cùng của backend trước ``before``. Khi đang chạy, có giá thì mỗi phút một
        dòng, mất mạng thì khoảng 10 phút một dòng (lần thử đọc tin Fed)."""
        with self._engine.connect() as conn:
            got = [conn.scalar(select(func.max(c)).where(c < ensure_utc(before))) for c in (
                entry_block_log.c.at, source_checks.c.at, job_log.c.at, event_log.c.recorded_at,
                spread_minutes.c.ingested_at)]
        return max((ensure_utc(t) for t in got if t is not None), default=None)
