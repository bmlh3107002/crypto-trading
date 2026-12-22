"""Kho nến (ING-01..03): ghi chỉ-thêm, đọc point-in-time, tìm nến thiếu. Chỉ PostgreSQL."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, insert, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crypto_trading.common.time import ensure_utc, from_epoch_ms
from crypto_trading.contracts.candle import DELTAS, Candle
from crypto_trading.ingestion.candles import IngestPlan, Series, plan_ingest
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import candle_quarantine, candles

_CHUNK = 1000


def _open_time(row: Any) -> datetime | None:
    try:
        return from_epoch_ms(row[0])
    except (TypeError, ValueError, IndexError, KeyError):
        return None


class CandleStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    @staticmethod
    def _where(s: Series):
        c = candles.c
        return and_(c.env == s.env.value, c.symbol == s.symbol, c.timeframe == s.timeframe.value)

    @staticmethod
    def _candle(r: Any) -> Candle:
        return Candle.model_validate(dict(r))

    def ingest(self, s: Series, rows: Iterable[Any], *, server_time: datetime,
               ingested_at: datetime, backfill: bool) -> IngestPlan:
        """Kiểm + ghi một lô trong **một transaction** (1-C08). Khóa theo chuỗi nến: hai tiến
        trình cùng nạp → bên sau thấy nến của bên trước → trùng, không nhân đôi (1-C13)."""
        rows = list(rows)
        key = int.from_bytes(hashlib.sha256(f"{s.env}|{s.symbol}|{s.timeframe}".encode())
                             .digest()[:8], "big", signed=True)
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})
            c = candles.c
            q = select(candles).where(self._where(s)).ext(distinct_on(c.open_time)).order_by(
                c.open_time, c.revision.desc())
            opens = [t for t in map(_open_time, rows) if t is not None]
            existing: dict[datetime, Candle] = {}
            if opens:
                q = q.where(c.open_time.between(min(opens), max(opens)))
                existing = {x.open_time: x for x in map(self._candle, conn.execute(q).mappings())}
            plan = plan_ingest(rows, existing, series=s, server_time=server_time,
                               ingested_at=ingested_at, backfill=backfill)
            values = [x.model_dump() | {"env": x.env.value, "timeframe": x.timeframe.value,
                                        "flags": sorted(f.value for f in x.flags)}
                      for x in plan.candles]
            for i in range(0, len(values), _CHUNK):
                conn.execute(insert(candles), values[i:i + _CHUNK])
            for bad in plan.quarantine:
                conn.execute(pg_insert(candle_quarantine).values(
                    fingerprint=bad.fingerprint(s), received_at=ingested_at, env=s.env.value,
                    symbol=s.symbol, timeframe=s.timeframe.value, reason=bad.reason,
                    raw=bad.payload(),
                ).on_conflict_do_nothing(index_elements=["fingerprint"]))
        return plan

    def bounds(self, s: Series) -> tuple[datetime, datetime] | None:
        """(open_time đầu, open_time cuối) đang lưu; ``None`` = chưa có nến nào."""
        q = select(func.min(candles.c.open_time), func.max(candles.c.open_time)).where(
            self._where(s))
        with self._engine.connect() as conn:
            lo, hi = conn.execute(q).one()
        return (ensure_utc(lo), ensure_utc(hi)) if lo is not None else None

    def missing(self, s: Series) -> list[tuple[datetime, datetime]]:
        """Khoảng thiếu giữa nến đầu và nến cuối: (nến thiếu đầu, nến thiếu cuối). Crypto chạy
        24/7 nên mọi giờ đều phải có nến."""
        q = select(candles.c.open_time).where(self._where(s)).distinct().order_by(
            candles.c.open_time)
        with self._engine.connect() as conn:
            opens = [ensure_utc(t) for (t,) in conn.execute(q)]
        d = DELTAS[s.timeframe]
        return [(a + d, b - d) for a, b in zip(opens, opens[1:], strict=False) if b - a > d]

    def read(self, s: Series, *, as_of: datetime, limit: int) -> list[Candle]:
        """``limit`` nến mới nhất **đã biết tại** ``as_of`` (``available_at <= as_of``), cũ → mới.
        Mỗi giờ lấy revision mới nhất trong số đã biết lúc đó."""
        if limit < 1:
            raise ValueError("limit phải ≥ 1")
        c = candles.c
        q = (select(candles).where(self._where(s), c.available_at <= ensure_utc(as_of))
             .ext(distinct_on(c.open_time))
             .order_by(c.open_time.desc(), c.revision.desc()).limit(limit))
        with self._engine.connect() as conn:
            rows = conn.execute(q).mappings().all()
        return [self._candle(r) for r in reversed(rows)]

    def quarantine_counts(self, s: Series) -> dict[str, int]:
        c = candle_quarantine.c
        q = select(c.reason, func.count()).where(
            c.env == s.env.value, c.symbol == s.symbol, c.timeframe == s.timeframe.value,
        ).group_by(c.reason)
        with self._engine.connect() as conn:
            return {r: n for r, n in conn.execute(q)}
