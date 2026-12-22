"""Kho ``market_metrics`` (ING-08, ING-09): ghi chỉ-thêm, đọc point-in-time. Chỉ PostgreSQL."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, insert, select, text
from sqlalchemy.dialects.postgresql import distinct_on

from crypto_trading.common.enums import BinanceEnv, Metric
from crypto_trading.common.time import ensure_utc
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import market_metrics

BACKFILL, REVISED = "BACKFILL", "REVISED"


@dataclass(frozen=True)
class Point:
    at: datetime
    value: Decimal
    available_at: datetime
    revision: int
    flags: tuple[str, ...]


@dataclass(frozen=True)
class Written:
    accepted: int = 0
    revised: int = 0
    duplicates: int = 0


class MetricStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    @staticmethod
    def _where(env: BinanceEnv, symbol: str, metric: Metric):
        c = market_metrics.c
        return and_(c.env == env.value, c.symbol == symbol, c.metric == metric.value)

    def write(self, env: BinanceEnv, symbol: str,
              rows: Sequence[tuple[datetime, Mapping[Metric, Decimal]]], *, ingested_at: datetime,
              backfill_lag: timedelta | None) -> Written:
        """Ghi một lô trong **một transaction**. ``backfill_lag``: nạp lịch sử lần đầu,
        ``available_at = at + lag`` (không muộn hơn lúc nhận thật); ``None``:
        ``available_at`` = lúc nhận thật. Số khác bản đã có
        → revision mới, luôn ``available_at`` = lúc nhận."""
        if not rows:
            return Written()
        c, out = market_metrics.c, {"accepted": 0, "revised": 0, "duplicates": 0}
        lo, hi = min(t for t, _ in rows), max(t for t, _ in rows)
        key = int.from_bytes(hashlib.sha256(f"metrics|{env}|{symbol}".encode()).digest()[:8],
                             "big", signed=True)
        new = []
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})
            for metric in sorted({m for _, v in rows for m in v}):
                q = (select(c.at, c.value, c.revision)
                     .where(self._where(env, symbol, metric), c.at.between(lo, hi))
                     .ext(distinct_on(c.at)).order_by(c.at, c.revision.desc()))
                have = {ensure_utc(t): (v, r) for t, v, r in conn.execute(q)}
                for at, values in rows:
                    value, old = values[metric], have.get(at)
                    if old is not None and old[0] == value:
                        out["duplicates"] += 1
                        continue
                    available, flags = max(ingested_at, at), []
                    if old is not None:
                        flags, out["revised"] = [REVISED], out["revised"] + 1
                    else:
                        out["accepted"] += 1
                        if backfill_lag is not None:
                            flags, available = [BACKFILL], min(at + backfill_lag, available)
                    new.append({
                        "env": env.value, "symbol": symbol, "metric": metric.value, "at": at,
                        "revision": old[1] + 1 if old else 0, "value": value,
                        "ingested_at": ingested_at, "available_at": available, "flags": flags})
            for i in range(0, len(new), 1000):
                conn.execute(insert(market_metrics), new[i:i + 1000])
        return Written(**out)

    def times(self, env: BinanceEnv, symbol: str, metric: Metric) -> list[datetime]:
        """Mọi mốc đang có, cũ → mới."""
        c = market_metrics.c
        q = select(c.at).where(self._where(env, symbol, metric)).distinct().order_by(c.at)
        with self._engine.connect() as conn:
            return [ensure_utc(t) for (t,) in conn.execute(q)]

    def read(self, env: BinanceEnv, symbol: str, metric: Metric, *, as_of: datetime,
             limit: int = 1, at: datetime | None = None) -> list[Point]:
        """``limit`` mốc mới nhất **đã biết tại** ``as_of``, cũ → mới; ``at``: đúng một mốc."""
        c = market_metrics.c
        q = select(c.at, c.value, c.available_at, c.revision, c.flags).where(
            self._where(env, symbol, metric), c.available_at <= ensure_utc(as_of))
        if at is not None:
            q = q.where(c.at == at)
        q = q.ext(distinct_on(c.at)).order_by(c.at.desc(), c.revision.desc()).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(q).all()
        return [Point(ensure_utc(t), v, ensure_utc(av), r, tuple(f))
                for t, v, av, r, f in reversed(rows)]

    def count(self) -> int:
        with self._engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(market_metrics)).scalar_one()
