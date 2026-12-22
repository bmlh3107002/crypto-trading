"""Luồng nền cho các nguồn chính thức (ING-10, ING-12). Mỗi nguồn một luồng: nguồn treo không làm
chậm nguồn khác.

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

from crypto_trading.common.enums import EconomicEvent, OfficialSource, SourceStatus
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.ingestion.sources import bea, bls, fed_fomc
from crypto_trading.ingestion.sources.base import Fetcher, SourceError, SourceInvalid
from crypto_trading.storage.official import CalendarStore

log = logging.getLogger("crypto_trading.official")

BASE_RETRY, MAX_RETRY = timedelta(minutes=1), timedelta(hours=1)
TICK = 15.0
CALENDAR_EVERY, CALENDAR_STALE = timedelta(hours=6), timedelta(hours=26)

E_ = EconomicEvent
#: Nguồn nào cho biết loại sự kiện nào.
EVENTS_OF: dict[OfficialSource, tuple[EconomicEvent, ...]] = {
    OfficialSource.FED_CALENDAR: (E_.FOMC_STATEMENT, E_.FOMC_PRESS_CONFERENCE, E_.FOMC_MINUTES),
    OfficialSource.BEA_CALENDAR: (E_.PCE, E_.GDP),
    OfficialSource.BLS_CALENDAR: (E_.CPI, E_.NFP),
}


@dataclass(frozen=True)
class Job:
    source: OfficialSource
    #: Tải + ghi; trả số dòng mới. Lỗi → ``SourceError`` / ``SourceInvalid``.
    run: Callable[[datetime], int]
    every: timedelta = CALENDAR_EVERY
    stale_after: timedelta = CALENDAR_STALE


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


class OfficialFeed:
    def __init__(self, jobs: list[Job], *, clock: Clock = utcnow,
                 close: Callable[[], None] | None = None) -> None:
        self._jobs = {j.source: j for j in jobs}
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
            if st.invalid:
                status = SourceStatus.INVALID
            elif st.last_ok_at is None:
                status = SourceStatus.MISSING
            elif not timedelta(0) <= now - st.last_ok_at <= self._jobs[s].stale_after:
                status = SourceStatus.STALE
            else:
                status = SourceStatus.HEALTHY
            out.append(SourceView(s, status, st.last_ok_at, st.error))
        return out

    def run_due(self, source: OfficialSource) -> bool:
        """Tải nguồn nếu đến hạn; trả ``True`` nếu tải được. Không ném lỗi."""
        now, job, st = self._clock(), self._jobs[source], self._states[source]
        if st.next_at is not None and now < st.next_at:
            return False
        try:
            written = job.run(now)
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            code = str(e) if isinstance(e, SourceError) else type(e).__name__
            wait = min(BASE_RETRY * 2 ** min(st.failures, 10), MAX_RETRY)
            # Lỗi mạng sau khi trang hỏng: vẫn chưa có bản đọc được nào → giữ INVALID.
            new = replace(st, error=code, invalid=st.invalid or isinstance(e, SourceInvalid),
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


def calendar_jobs(store: CalendarStore, fetcher: Fetcher) -> list[Job]:
    S = OfficialSource
    return [
        Job(S.FED_CALENDAR,
            lambda now: store.sync(S.FED_CALENDAR, fed_fomc.collect(fetcher.get, now), now)),
        Job(S.BEA_CALENDAR,
            lambda now: store.sync(S.BEA_CALENDAR, bea.collect(fetcher.get, now), now)),
        Job(S.BLS_CALENDAR, lambda now: store.sync(S.BLS_CALENDAR, bls.collect(now), now)),
    ]


def official_feed(calendar: CalendarStore) -> OfficialFeed:
    fetcher = Fetcher(frozenset({fed_fomc.HOST}) | bea.HOSTS)
    return OfficialFeed(calendar_jobs(calendar, fetcher), close=fetcher.close)
