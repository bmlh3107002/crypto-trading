"""Luồng nền cho các nguồn chính thức (ING-10, ING-11, ING-12). Mỗi nguồn một luồng: nguồn treo
không làm chậm nguồn khác.

**Nguồn không khỏe = "chưa biết"**, không phải "không có tin": chưa tải được lần nào từ lúc
khởi động, quá ``stale_after`` không tải được, hoặc nội dung lạ → khác ``HEALTHY`` và mọi loại sự
kiện của nguồn đó nằm trong ``unknown_events``. Bên chặn lệnh (GĐ2) **phải** coi loại đó là đang
có tin.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from crypto_trading.common.enums import EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.ingestion.sources import bea, bls, fed_fomc, fed_news
from crypto_trading.ingestion.sources.base import Fetcher, SourceError, SourceInvalid
from crypto_trading.ingestion.sources.fed_news import NewsItem
from crypto_trading.storage.official import CalendarStore, CheckStore, NewsStore

log = logging.getLogger("crypto_trading.official")

BASE_RETRY, MAX_RETRY = timedelta(minutes=1), timedelta(hours=1)
TICK = 15.0
CALENDAR_EVERY, CALENDAR_STALE = timedelta(hours=6), timedelta(hours=26)
NEWS_EVERY, NEWS_STALE = timedelta(minutes=10), timedelta(hours=1)
STATUS_EVERY, STATUS_STALE = timedelta(minutes=1), timedelta(minutes=5)

E_ = EconomicEvent
#: Nguồn nào cho biết loại sự kiện nào.
EVENTS_OF: dict[OfficialSource, tuple[EconomicEvent, ...]] = {
    OfficialSource.FED_CALENDAR: (E_.FOMC_STATEMENT, E_.FOMC_PRESS_CONFERENCE, E_.FOMC_MINUTES),
    OfficialSource.BEA_CALENDAR: (E_.PCE, E_.GDP),
    OfficialSource.BLS_CALENDAR: (E_.CPI, E_.NFP),
}
#: Nguồn có ghi lại từng lần tải (bảng ``source_checks``).
CHECKED = frozenset({*EVENTS_OF, OfficialSource.FED_NEWS})


@dataclass(frozen=True)
class Job:
    source: OfficialSource
    #: Tải + ghi; trả số dòng mới. Lỗi → ``SourceError`` / ``SourceInvalid``.
    run: Callable[[datetime], int]
    every: timedelta = CALENDAR_EVERY
    stale_after: timedelta = CALENDAR_STALE
    max_retry: timedelta = MAX_RETRY


@dataclass(frozen=True)
class JobState:
    last_ok_at: datetime | None = None
    error: str | None = None
    invalid: bool = False
    failures: int = 0
    next_at: datetime | None = None


@dataclass(frozen=True)
class SourceView:
    source: OfficialSource
    status: SourceStatus
    last_ok_at: datetime | None
    error: str | None


def source_status(last_ok_at: datetime | None, invalid: bool, stale_after: timedelta,
                  now: datetime) -> SourceStatus:
    if invalid:
        return SourceStatus.INVALID
    if last_ok_at is None:
        return SourceStatus.MISSING
    if not timedelta(0) <= now - last_ok_at <= stale_after:
        return SourceStatus.STALE
    return SourceStatus.HEALTHY


class OfficialFeed:
    """``checks``: ghi lại mỗi lần tải lịch và tin Fed, để các bản phân tích (EVT-01, NWS-01) và
    ``ct-replay`` biết nguồn có khỏe không tại một lúc bất kỳ. Cổng chặn lệnh **không** dùng bảng
    này: nó dùng trạng thái trong bộ nhớ, sau khi khởi động lại phải tải được mới hết "chưa
    biết"."""

    def __init__(self, jobs: list[Job], *, clock: Clock = utcnow,
                 close: Callable[[], None] | None = None,
                 checks: CheckStore | None = None) -> None:
        self._jobs = {j.source: j for j in jobs}
        self._checks = checks
        self._clock, self._close = clock, close
        self._lock = threading.Lock()
        self._states = {s: JobState() for s in self._jobs}
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def views(self) -> list[SourceView]:
        """Tính lúc đọc theo giờ hiện tại: luồng nền chết thì trạng thái tự thành ``STALE``."""
        now, out = self._clock(), []
        with self._lock:
            states = dict(self._states)
        for s, st in states.items():
            status = source_status(st.last_ok_at, st.invalid, self._jobs[s].stale_after, now)
            out.append(SourceView(s, status, st.last_ok_at, st.error))
        return out

    def run_due(self, source: OfficialSource) -> bool:
        """Tải nguồn nếu đến hạn; trả ``True`` nếu tải được. Không ném lỗi."""
        now, job, st = self._clock(), self._jobs[source], self._states[source]
        if st.next_at is not None and now < st.next_at:
            return False
        bad_page = False
        try:
            written = job.run(now)
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            code = str(e) if isinstance(e, SourceError) else type(e).__name__
            bad_page = isinstance(e, SourceInvalid)
            wait = min(BASE_RETRY * 2 ** min(st.failures, 10), job.max_retry)
            # Lỗi mạng sau khi trang hỏng: vẫn chưa có bản đọc được nào → giữ INVALID.
            new = replace(st, error=code, invalid=st.invalid or bad_page,
                          failures=st.failures + 1, next_at=now + wait)
            log.warning("nguồn chính thức lỗi", extra={"source": source.value, "error": code,
                                                        "retry_s": wait.total_seconds()})
        else:
            new = JobState(last_ok_at=now, next_at=now + job.every)
            if written:
                log.info("nguồn chính thức có thay đổi", extra={"source": source.value,
                                                                 "rows": written})
        with self._lock:
            self._states[source] = new
        if self._checks is not None and source in CHECKED:
            try:
                self._checks.write(source, self._clock(), new.error, bad_page)
            except Exception as e:  # noqa: BLE001 — thiếu dòng này chỉ làm phân tích sớm "cũ"
                log.error("không ghi được lần tải nguồn",
                          extra={"source": source.value, "error_type": type(e).__name__})
        return new.error is None

    def _loop(self, source: OfficialSource) -> None:
        while not self._stop.is_set():
            self.run_due(source)
            self._stop.wait(TICK)

    def start(self) -> None:
        if not self._threads:
            self._threads = [threading.Thread(target=self._loop, args=(s,), daemon=True,
                                              name=f"ct-{s.value.lower()}") for s in self._jobs]
            for t in self._threads:
                t.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout)
        if self._close is not None:
            self._close()


def unknown_events(views: list[SourceView]) -> list[EconomicEvent]:
    """Loại sự kiện hiện **chưa biết** lịch (nguồn không khỏe hoặc không chạy)."""
    ok = {v.source for v in views if v.status is SourceStatus.HEALTHY}
    return [e for s, events in EVENTS_OF.items() if s not in ok for e in events]


def maintenance_state(feed: OfficialFeed | None, news: NewsStore,
                      now: datetime) -> tuple[bool | None, datetime | None]:
    """(sàn đang bảo trì?, từ lúc nào). ``None`` = **chưa biết** (quá 5 phút không hỏi được)."""
    source = OfficialSource.BINANCE_STATUS
    if not any(v.source is source and v.status is SourceStatus.HEALTHY
               for v in (feed.views() if feed is not None else [])):
        return None, None
    last = news.latest(source, as_of=now, limit=1)
    return (last[0].title != "NORMAL", last[0].available_at) if last else (None, None)


def calendar_jobs(store: CalendarStore, fetcher: Fetcher, clock: Clock = utcnow) -> list[Job]:
    S = OfficialSource
    # Lúc biết = lúc tải **xong** (``clock()`` tính sau ``collect``). Ghi theo lúc bắt đầu tải thì
    # job chạy giữa chừng sẽ ra kết quả khác khi ``ct-replay`` tính lại.
    return [
        Job(S.FED_CALENDAR,
            lambda now: store.sync(S.FED_CALENDAR, fed_fomc.collect(fetcher.get, now), clock())),
        Job(S.BEA_CALENDAR,
            lambda now: store.sync(S.BEA_CALENDAR, bea.collect(fetcher.get, now), clock())),
        Job(S.BLS_CALENDAR, lambda now: store.sync(S.BLS_CALENDAR, bls.collect(now), clock())),
    ]


class StatusSource(Protocol):
    def system_maintenance(self) -> bool: ...


def check_status(source: StatusSource, news: NewsStore, now: datetime) -> int:
    """Hỏi sàn có đang bảo trì không; chỉ ghi khi **đổi** so với dòng cuối."""
    from binance_gateway.errors import GatewayError

    try:
        title = "MAINTENANCE" if source.system_maintenance() else "NORMAL"
    except GatewayError as e:
        raise SourceError(str(e)) from None
    last = news.latest(OfficialSource.BINANCE_STATUS, as_of=now, limit=1)
    if last and last[0].title == title:
        return 0
    log.log(logging.WARNING if title == "MAINTENANCE" else logging.INFO, "trạng thái sàn",
            extra={"state": title})
    return news.write(OfficialSource.BINANCE_STATUS,
                      [NewsItem(now.isoformat(), title, "", None, now)], now)


def news_jobs(news: NewsStore, fetcher: Fetcher, status: StatusSource,
              clock: Clock = utcnow) -> list[Job]:
    S = OfficialSource
    # Lúc biết tin = lúc tải **xong**, như lịch ở trên.
    return [
        Job(S.FED_NEWS,
            lambda now: news.write(S.FED_NEWS, fed_news.collect(fetcher.get, now), clock()),
            NEWS_EVERY, NEWS_STALE, timedelta(minutes=15)),
        Job(S.BINANCE_STATUS, lambda now: check_status(status, news, now),
            STATUS_EVERY, STATUS_STALE, timedelta(minutes=5)),
    ]


def official_feed(calendar: CalendarStore, news: NewsStore, checks: CheckStore,
                  status: StatusSource, close_status: Callable[[], None]) -> OfficialFeed:
    # Mỗi nguồn chạy ở luồng riêng; httpx.Client dùng chung giữa các luồng được.
    fetcher = Fetcher(frozenset({fed_fomc.HOST}) | bea.HOSTS)

    def close() -> None:
        fetcher.close()
        close_status()
    return OfficialFeed(calendar_jobs(calendar, fetcher) + news_jobs(news, fetcher, status),
                        close=close, checks=checks)
