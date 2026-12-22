"""Đồng bộ nến qua REST (ING-03): nạp lịch sử lần đầu, nạp tiếp, vá nến thiếu.

- Chưa có nến → tải **đủ** ``history`` rồi mới ghi, trong một transaction (đứt giữa chừng → không
  ghi gì, lần sau làm lại — 1-C08). Cờ ``BACKFILL``.
- Đã có → tải lại ``RECHECK`` nến cuối (phát hiện sàn sửa số) + mọi nến mới; ``available_at`` = lúc
  nhận thật, kể cả nến nạp bù sau khi hệ thống tắt (1-C07).
- Vá tối đa ``MAX_GAPS`` khoảng thiếu mỗi lần. Sàn cũng không có → vẫn báo thiếu, không nội suy.

Giờ server Binance đo **trước** mỗi lần tải; không đo được → không nạp (1-C11). Lỗi gateway nổi lên
cho bên gọi; lô đã ghi trước đó vẫn đúng.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from crypto_trading.common.time import EPOCH, Clock, from_epoch_ms, to_epoch_ms, utcnow
from crypto_trading.contracts.candle import DELTAS
from crypto_trading.ingestion.candles import IngestPlan, Series
from crypto_trading.storage.candles import CandleStore

RECHECK = 3
MAX_GAPS = 5
PAGE = 1000


class KlineSource(Protocol):
    def sync_time(self) -> int | None: ...
    def klines(self, symbol: str, interval: str, *, start_ms: int, end_ms: int,
               limit: int) -> list[Any]: ...


class SyncError(RuntimeError):
    pass


@dataclass(frozen=True)
class SyncResult:
    accepted: int
    duplicates: int
    revised: int
    quarantined: int
    last_open: datetime | None
    missing: tuple[tuple[datetime, datetime], ...]

    @property
    def complete(self) -> bool:
        return self.last_open is not None and not self.missing


def _floor(t: datetime, d: timedelta) -> datetime:
    return EPOCH + ((t - EPOCH) // d) * d


def fetch_range(src: KlineSource, s: Series, start: datetime, end: datetime) -> list[Any]:
    """Mọi dòng có ``open_time`` trong ``[start, end]``, theo trang."""
    d, rows = DELTAS[s.timeframe], []
    while start <= end:
        page = src.klines(s.symbol, s.timeframe.value, start_ms=to_epoch_ms(start),
                          end_ms=to_epoch_ms(end), limit=PAGE)
        rows += page
        if len(page) < PAGE:
            break
        try:
            last = from_epoch_ms(page[-1][0])
        except (TypeError, ValueError, IndexError, KeyError):
            raise SyncError("BAD_PAGE") from None
        if last < start:  # trang không tiến lên → dừng, không lặp vô hạn
            raise SyncError("NO_PROGRESS")
        start = last + d
    return rows


def sync_series(src: KlineSource, store: CandleStore, s: Series, *, history: timedelta,
                clock: Clock = utcnow) -> SyncResult:
    d = DELTAS[s.timeframe]
    plans: list[IngestPlan] = []

    def server_now() -> datetime:
        ms = src.sync_time()
        if ms is None:
            raise SyncError("SERVER_TIME_UNKNOWN")
        return from_epoch_ms(ms)

    def load(start: datetime, end: datetime, now: datetime, backfill: bool) -> None:
        rows = fetch_range(src, s, start, end)
        plans.append(store.ingest(s, rows, server_time=now, ingested_at=clock(),
                                  backfill=backfill))

    now = server_now()
    last_closed = _floor(now, d) - d
    have = store.bounds(s)
    if have is None:
        load(_floor(now - history, d), last_closed, now, backfill=True)
    else:
        load(min(have[1] - (RECHECK - 1) * d, last_closed), last_closed, now, backfill=False)
        for lo, hi in store.missing(s)[:MAX_GAPS]:
            load(lo, hi, now, backfill=False)
    have = store.bounds(s)
    missing = store.missing(s)
    if have is not None and have[1] < last_closed:  # thiếu ở đuôi cũng là thiếu
        missing.append((have[1] + d, last_closed))
    return SyncResult(
        accepted=sum(p.accepted for p in plans), duplicates=sum(p.duplicates for p in plans),
        revised=sum(p.revised for p in plans),
        quarantined=sum(len(p.quarantine) for p in plans),
        last_open=have[1] if have else None, missing=tuple(missing))
