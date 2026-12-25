"""Kho lịch kinh tế (ING-10) và tin chính thức (ING-11): ghi chỉ-thêm theo phiên
bản, đọc point-in-time. Chỉ PostgreSQL."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select, text
from sqlalchemy.dialects.postgresql import distinct_on

from crypto_trading.common.enums import EconomicEvent, OfficialSource
from crypto_trading.common.time import ensure_utc
from crypto_trading.ingestion.sources.base import CalendarEntry, SourceInvalid
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import calendar_events, official_news, source_checks

_LOCK_CALENDAR, _LOCK_NEWS = 7_201_005, 7_201_006
#: Mất nhiều hơn chừng này sự kiện sắp tới trong một lần tải → nghi trang hỏng, không ghi gì.
MAX_REMOVALS = 2


@dataclass(frozen=True)
class CalendarRow:
    source: OfficialSource
    key: str
    revision: int
    event: EconomicEvent
    event_at: datetime
    all_day: bool
    removed: bool
    detail: dict[str, Any]
    available_at: datetime


class CalendarStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    @staticmethod
    def _latest(conn, as_of: datetime | None, source: OfficialSource | None) -> list[CalendarRow]:
        c = calendar_events.c
        q = select(calendar_events)
        if as_of is not None:
            q = q.where(c.available_at <= ensure_utc(as_of))
        if source is not None:
            q = q.where(c.source == source.value)
        q = q.ext(distinct_on(c.source, c.key)).order_by(c.source, c.key, c.revision.desc())
        return [CalendarRow(OfficialSource(r.source), r.key, r.revision, EconomicEvent(r.event),
                            ensure_utc(r.event_at), r.all_day, r.removed, r.detail,
                            ensure_utc(r.available_at)) for r in conn.execute(q)]

    def read(self, *, as_of: datetime, start: datetime, end: datetime) -> list[CalendarRow]:
        """Bản mới nhất **đã biết tại** ``as_of`` của các sự kiện trong [start, end), gồm cả sự kiện
        đã bị gỡ. Lọc khoảng **sau** khi chọn bản mới nhất: sự kiện bị dời ra ngoài khoảng không
        được trả về bằng bản cũ."""
        with self._engine.connect() as conn:
            rows = self._latest(conn, as_of, None)
        return sorted((r for r in rows if start <= r.event_at < end),
                      key=lambda r: (r.event_at, r.key))

    def sync(self, source: OfficialSource, entries: Sequence[CalendarEntry],
             now: datetime) -> int:
        """Ghi **toàn bộ** sự kiện nguồn đang công bố trong một transaction; trả số dòng mới. Sự
        kiện sắp tới không còn trong danh sách → bản ``removed``."""
        if len({e.key for e in entries}) != len(entries):
            raise SourceInvalid("DUPLICATE_EVENT")
        new: list[dict[str, Any]] = []

        def add(key: str, old: CalendarRow | None, e: CalendarEntry | CalendarRow,
                removed: bool) -> None:
            new.append({"source": source.value, "key": key,
                        "revision": old.revision + 1 if old else 0, "event": e.event.value,
                        "event_at": e.event_at, "all_day": e.all_day, "removed": removed,
                        "detail": e.detail, "available_at": now})
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_CALENDAR})
            have = {r.key: r for r in self._latest(conn, None, source)}
            for e in entries:
                old = have.get(e.key)
                if old is None or old.removed or (old.event, old.event_at, old.all_day,
                                                  old.detail) != (e.event, e.event_at, e.all_day,
                                                                  e.detail):
                    add(e.key, old, e, False)
            seen = {e.key for e in entries}
            gone = [r for r in have.values()
                    if r.key not in seen and not r.removed and r.event_at > now]
            if len(gone) > MAX_REMOVALS:
                raise SourceInvalid("TOO_MANY_REMOVALS")
            for r in gone:
                add(r.key, r, r, True)
            if new:
                conn.execute(insert(calendar_events), new)
        return len(new)


@dataclass(frozen=True)
class LastChecks:
    """``invalid``: từ lần tải được gần nhất tới giờ có lần trang trả nội dung lạ."""
    last_ok_at: datetime | None
    invalid: bool


class CheckStore:
    """Các lần tải lịch và tin Fed (EVT-01, NWS-01)."""

    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def write(self, source: OfficialSource, at: datetime, error: str | None,
              invalid: bool) -> None:
        with self._engine.begin() as conn:
            conn.execute(insert(source_checks).values(
                source=source.value, at=ensure_utc(at), error=error and error[:64],
                invalid=invalid))

    def last(self, *, as_of: datetime) -> dict[OfficialSource, LastChecks]:
        """Biết tại ``as_of``. Nguồn chưa tải lần nào → không có trong kết quả."""
        c = source_checks.c
        ok = c.error.is_(None).label("ok")
        # Tối đa ba dòng một nguồn: lần cuối tải được, lần cuối lỗi mạng, lần cuối trang hỏng.
        q = (select(c.source, c.seq, c.at, c.invalid, ok).where(c.at <= ensure_utc(as_of))
             .ext(distinct_on(c.source, ok, c.invalid))
             .order_by(c.source, ok, c.invalid, c.seq.desc()))
        with self._engine.connect() as conn:
            rows = conn.execute(q).all()
        out = {}
        for s in {r.source for r in rows}:
            mine = [r for r in rows if r.source == s]
            good = next((r for r in mine if r.ok), None)
            out[OfficialSource(s)] = LastChecks(
                ensure_utc(good.at) if good else None,
                any(r.invalid and (good is None or r.seq > good.seq) for r in mine))
        return out


@dataclass(frozen=True)
class NewsRow:
    source: OfficialSource
    key: str
    revision: int
    title: str
    summary: str
    url: str | None
    published_at: datetime | None
    available_at: datetime
    category: str | None = None


class NewsStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def write(self, source: OfficialSource, items: Sequence[NewsItem], now: datetime) -> int:
        """Bài mới, hoặc bài đã có mà đổi tiêu đề / tóm tắt / liên kết → dòng mới; trả số dòng."""
        c, new = official_news.c, []
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_NEWS})
            q = (select(official_news)
                 .where(c.source == source.value, c.key.in_([i.key for i in items]))
                 .ext(distinct_on(c.key)).order_by(c.key, c.revision.desc()))
            have = {r.key: r for r in conn.execute(q)}
            for i in items:
                old = have.get(i.key)
                if old is None or (old.title, old.summary, old.url) != (i.title, i.summary, i.url):
                    new.append(vars(i) | {"source": source.value, "available_at": now,
                                          "revision": old.revision + 1 if old else 0})
            if new:
                conn.execute(insert(official_news), new)
        return len(new)

    def latest(self, source: OfficialSource, *, as_of: datetime, limit: int) -> list[NewsRow]:
        """Bài **đã biết tại** ``as_of``, bản mới nhất của mỗi bài, mới → cũ theo giờ đăng (bài
        không có giờ đăng: theo lúc nhận)."""
        c = official_news.c
        inner = (select(official_news)
                 .where(c.source == source.value, c.available_at <= ensure_utc(as_of))
                 .ext(distinct_on(c.key)).order_by(c.key, c.revision.desc())).subquery()
        q = select(inner).order_by(
            func.coalesce(inner.c.published_at, inner.c.available_at).desc(), inner.c.key)
        with self._engine.connect() as conn:
            rows = conn.execute(q.limit(limit)).all()
        return [NewsRow(OfficialSource(r.source), r.key, r.revision, r.title, r.summary, r.url,
                        ensure_utc(r.published_at) if r.published_at else None,
                        ensure_utc(r.available_at), r.category) for r in rows]
