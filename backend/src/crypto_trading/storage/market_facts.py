"""Kho chênh lệch mỗi phút (ING-13) và bộ lọc sàn có phiên bản (ING-06). Chỉ PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import ensure_utc
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import spread_minutes, symbol_rules

_LOCK_RULES = 7_201_003


@dataclass(frozen=True)
class SpreadMinute:
    symbol: str
    minute: datetime
    samples: int
    spread_bps_avg: Decimal
    spread_bps_median: Decimal
    spread_bps_max: Decimal
    bid: Decimal
    ask: Decimal


@dataclass(frozen=True)
class SpreadSummary:
    minutes: int
    samples: int
    avg_bps: Decimal | None
    max_bps: Decimal | None


class SpreadStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def write(self, env: BinanceEnv, rows: list[SpreadMinute], at: datetime) -> None:
        """Phút đã có (khởi động lại giữa phút) → giữ dòng đầu, không ghi đè."""
        if not rows:
            return
        with self._engine.begin() as conn:
            conn.execute(pg_insert(spread_minutes).on_conflict_do_nothing(),
                         [vars(r) | {"env": env.value, "ingested_at": at} for r in rows])

    def summary(self, env: BinanceEnv, symbol: str, *, now: datetime,
                window: timedelta) -> SpreadSummary:
        c = spread_minutes.c
        q = select(func.count(), func.coalesce(func.sum(c.samples), 0),
                   func.sum(c.spread_bps_avg * c.samples) / func.nullif(func.sum(c.samples), 0),
                   func.max(c.spread_bps_max)).where(
            c.env == env.value, c.symbol == symbol, c.minute >= now - window, c.minute < now)
        with self._engine.connect() as conn:
            n, samples, avg, top = conn.execute(q).one()
        return SpreadSummary(n, int(samples), round(avg, 4) if avg is not None else None, top)


class RulesStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    @staticmethod
    def _last(conn, env: BinanceEnv, symbol: str,
              as_of: datetime | None = None) -> tuple[SymbolRules, datetime] | None:
        c = symbol_rules.c
        q = select(c.rules, c.available_at).where(c.env == env.value, c.symbol == symbol)
        if as_of is not None:
            q = q.where(c.available_at <= ensure_utc(as_of))
        r = conn.execute(q.order_by(c.seq.desc()).limit(1)).first()
        return (SymbolRules.model_validate_json(r[0]) if isinstance(r[0], str)
                else SymbolRules.model_validate(r[0]), ensure_utc(r[1])) if r else None

    def last(self, env: BinanceEnv, symbol: str, *,
             as_of: datetime | None = None) -> tuple[SymbolRules, datetime] | None:
        """(bộ lọc, lúc hệ thống biết). ``as_of``: bộ lọc đã biết tại thời điểm đó."""
        with self._engine.connect() as conn:
            return self._last(conn, env, symbol, as_of)

    def save(self, env: BinanceEnv, rules: SymbolRules, at: datetime) -> list[str] | None:
        """Ghi nếu khác bản cuối. Trả các trường đã đổi; ``[]`` = không đổi; ``None`` = bản đầu."""
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_RULES})
            old = self._last(conn, env, rules.symbol)
            changed = rules.changed_from(old[0]) if old is not None else None
            if changed == []:
                return []
            body = rules.model_dump(mode="json") | {"order_types": sorted(rules.order_types)}
            conn.execute(insert(symbol_rules).values(
                env=env.value, symbol=rules.symbol, available_at=at, rules=body))
        return changed
