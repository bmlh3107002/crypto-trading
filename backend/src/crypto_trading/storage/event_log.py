"""Nhật ký sự kiện (ORC-01): suy ra từ các bảng dữ liệu, ghi chỉ-thêm. Chỉ PostgreSQL.

- ``derive`` là phép tính thuần từ dữ liệu đã lưu: cùng khoảng → cùng sự kiện, cùng thứ tự. Bản
  chạy lại (ORC-03) dùng lại chính hàm này.
- Lúc biết = ``max(ingested_at, available_at)``: ``available_at`` một mình có thể là giả định.
- Dòng ``BACKFILL`` (lịch sử nạp lần đầu) **không** thành sự kiện: đó là quá khứ, không phải việc
  vừa xảy ra. Dữ liệu lỡ lúc backend tắt không mang cờ này → vẫn thành sự kiện, theo lúc nhận.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, Table, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB, insert

from crypto_trading.common.enums import OfficialSource, SourceStatus, Timeframe
from crypto_trading.common.time import ensure_utc
from crypto_trading.contracts.candle import DELTAS
from crypto_trading.ingestion.official_feed import NEWS_STALE, source_status
from crypto_trading.orchestrator.events import Event, EventType
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import (
    calendar_events,
    candles,
    event_log,
    market_metrics,
    official_news,
    source_checks,
    symbol_rules,
)

#: Quét lại chừng này trước mốc đã ghi: bắt dòng commit chậm có lúc biết hơi cũ.
OVERLAP = timedelta(days=1)
_CHUNK = 1000


def _rows(conn: Connection, t: Table, lo: datetime | None, hi: datetime) -> Iterator[Any]:
    """Dòng có lúc biết trong ``(lo, hi]``, kèm cột ``known``."""
    c = t.c
    known = func.greatest(c.ingested_at, c.available_at) if "ingested_at" in c else c.available_at
    q = select(t, known.label("known")).where(known <= hi)
    if lo is not None:
        q = q.where(known > lo)
    if "flags" in c:
        q = q.where(~cast(c.flags, JSONB).contains(["BACKFILL"]))
    yield from conn.execute(q)


def _iso(t: datetime) -> str:
    return ensure_utc(t).isoformat()


def _recoveries(conn: Connection, lo: datetime | None, hi: datetime) -> Iterator[Event]:
    """Lần tải được đầu tiên sau lúc tin Fed "chưa biết" (máy vừa bật, mất mạng lâu, trang hỏng).
    Không có nó thì bản phân tích chạy ngay trước lần tải đó nằm mãi ở "chưa biết" tới giờ sau."""
    c, source = source_checks.c, OfficialSource.FED_NEWS.value
    q = select(source_checks).where(c.source == source, c.at <= hi).order_by(c.seq)
    if lo is not None:
        q = q.where(c.at >= lo - NEWS_STALE)  # đủ để biết trạng thái ngay trước mỗi dòng
    last_ok, invalid = None, False
    for r in conn.execute(q):
        if r.error is not None:
            invalid = invalid or r.invalid
            continue
        before = source_status(last_ok, invalid, NEWS_STALE, r.at)
        if before is not SourceStatus.HEALTHY and (lo is None or r.at > lo):
            yield Event(EventType.SOURCE_RECOVERED, source, f"s{r.seq}", r.at, r.at,
                        {"source": source, "seq": r.seq})
        last_ok, invalid = r.at, False


def derive(conn: Connection, lo: datetime | None, hi: datetime) -> list[Event]:
    """Mọi sự kiện biết được trong ``(lo, hi]``, theo thứ tự nhân quả. ``lo = None``: từ đầu."""
    E, out = EventType, []
    for r in _rows(conn, candles, lo, hi):
        out.append(Event(
            E.CANDLE_CLOSED, f"{r.env}:{r.symbol}:{r.timeframe}",
            f"{_iso(r.open_time)}:r{r.revision}",
            ensure_utc(r.open_time) + DELTAS[Timeframe(r.timeframe)], r.known,
            {"env": r.env, "symbol": r.symbol, "timeframe": r.timeframe,
             "open_time": _iso(r.open_time), "revision": r.revision}))
    for r in _rows(conn, market_metrics, lo, hi):
        out.append(Event(
            E.METRIC_UPDATED, f"{r.env}:{r.symbol}:{r.metric}", f"{_iso(r.at)}:r{r.revision}",
            r.at, r.known,
            {"env": r.env, "symbol": r.symbol, "metric": r.metric, "at": _iso(r.at),
             "revision": r.revision}))
    for r in _rows(conn, calendar_events, lo, hi):
        # Không biết nguồn đổi lịch lúc nào, chỉ biết lúc hệ thống thấy. Giờ ra tin ở ``event_at``.
        out.append(Event(
            E.CALENDAR_UPDATED, f"{r.source}:{r.key}", f"r{r.revision}", r.known, r.known,
            {"source": r.source, "key": r.key, "revision": r.revision, "event": r.event,
             "event_at": _iso(r.event_at), "all_day": r.all_day, "removed": r.removed}))
    for r in _rows(conn, official_news, lo, hi):
        ref = {"source": r.source, "key": r.key, "revision": r.revision}
        if r.source == OfficialSource.BINANCE_STATUS.value:
            out.append(Event(E.EXCHANGE_STATUS, r.source, f"{r.key}:r{r.revision}", r.known,
                             r.known, ref | {"state": r.title}))
        else:
            # Giờ đăng có thể nhanh hơn giờ máy vài phút, hoặc trống.
            out.append(Event(E.NEWS_PUBLISHED, f"{r.source}:{r.key}", f"r{r.revision}",
                             min(r.published_at or r.known, r.known), r.known, ref))
    for r in _rows(conn, symbol_rules, lo, hi):
        out.append(Event(E.RULES_CHANGED, f"{r.env}:{r.symbol}", f"s{r.seq}", r.known, r.known,
                         {"env": r.env, "symbol": r.symbol, "seq": r.seq}))
    out += _recoveries(conn, lo, hi)
    return sorted(out, key=lambda e: e.order_key)


def read_log(conn: Connection, *, as_of: datetime, since: datetime | None = None,
             limit: int | None = None) -> list[Event]:
    """Sự kiện **đã biết tại** ``as_of`` (sau ``since`` nếu có), theo thứ tự nhân quả."""
    c = event_log.c
    # Xếp theo byte như Python, không theo ngôn ngữ của DB.
    q = select(event_log).where(c.known_at <= ensure_utc(as_of)).order_by(
        c.known_at, *(x.collate("C") for x in (c.event_type, c.subject, c.version)))
    if since is not None:
        q = q.where(c.known_at > ensure_utc(since))
    return [Event(EventType(r.event_type), r.subject, r.version, r.occurred_at, r.known_at,
                  r.payload) for r in conn.execute(q.limit(limit))]


class EventLogStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def scan(self, now: datetime) -> list[Event]:
        """Ghi các sự kiện chưa có, biết được tới ``now``; trả đúng những sự kiện vừa ghi.

        Mốc quét tính từ chính nhật ký, không lưu riêng. Không bao giờ lấy mốc sau ``now``: giờ máy
        từng chạy nhanh rồi được chỉnh lại thì không bỏ sót dữ liệu ở giữa."""
        now, c = ensure_utc(now), event_log.c
        with self._engine.begin() as conn:
            last = conn.scalar(select(func.max(c.known_at)))
            lo = min(last, now) - OVERLAP if last is not None else None
            events = derive(conn, lo, now)
            q = select(c.event_id)
            have = set(conn.scalars(q.where(c.known_at > lo) if lo is not None else q))
            new = [e for e in events if e.event_id not in have]
            rows = [{"event_id": e.event_id, "event_type": e.event_type.value,
                     "subject": e.subject, "version": e.version, "occurred_at": e.occurred_at,
                     "known_at": e.known_at, "recorded_at": now, "payload": e.payload}
                    for e in new]
            for i in range(0, len(rows), _CHUNK):
                conn.execute(insert(event_log).on_conflict_do_nothing(), rows[i:i + _CHUNK])
        return new

    def read(self, *, as_of: datetime, since: datetime | None = None,
             limit: int | None = None) -> list[Event]:
        with self._engine.connect() as conn:
            return read_log(conn, as_of=as_of, since=since, limit=limit)

    def newest(self, *, as_of: datetime, limit: int) -> list[Event]:
        """``limit`` sự kiện biết sau cùng, mới → cũ."""
        c = event_log.c
        q = (select(c.known_at).where(c.known_at <= ensure_utc(as_of))
             .order_by(c.known_at.desc()).limit(limit))
        with self._engine.connect() as conn:
            times = list(conn.scalars(q))
            if not times:
                return []
            # Nhiều sự kiện có thể cùng một lúc biết: đọc đủ rồi mới cắt, theo đúng thứ tự nhân quả.
            got = read_log(conn, as_of=as_of, since=times[-1] - timedelta(microseconds=1))
        return got[::-1][:limit]

    def counts(self, *, as_of: datetime, since: datetime) -> dict[EventType, int]:
        c = event_log.c
        q = (select(c.event_type, func.count()).where(
            c.known_at <= ensure_utc(as_of), c.known_at > ensure_utc(since))
            .group_by(c.event_type).order_by(c.event_type))
        with self._engine.connect() as conn:
            return {EventType(t): n for t, n in conn.execute(q)}
