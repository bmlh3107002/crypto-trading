"""API trạng thái bộ điều phối (DSH-03). Chỉ đọc. Lỗi chỉ là mã ngắn; kết quả job không đưa ra."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel

from crypto_trading.common.enums import SourceStatus
from crypto_trading.common.time import Clock
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.jobs import JobRunner, JobState
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore

#: Nhịp quét 10 giây; job chạy cùng luồng, mỗi job tối đa bằng hạn của nó.
STALE_AFTER = timedelta(minutes=5)
DAY = timedelta(days=1)
DEAD_DAYS = timedelta(days=7)
SHOW = 20


class EventOut(BaseModel):
    event_type: EventType
    subject: str
    occurred_at: datetime
    known_at: datetime


class EventCount(BaseModel):
    event_type: EventType
    count: int


class HandlerOut(BaseModel):
    """``stuck``: lần chạy trước quá hạn mà vẫn chưa xong → loại job này đang đứng."""
    job_type: str
    version: str
    stuck: bool


class JobOut(BaseModel):
    job_type: str
    version: str
    state: JobState
    attempt: int
    at: datetime
    error_code: str | None
    event_type: str | None
    subject: str | None


class OrchestratorView(BaseModel):
    """``scan_status`` khác HEALTHY → các danh sách dưới có thể thiếu sự kiện mới."""
    as_of: datetime
    scan_status: SourceStatus
    scanned_at: datetime | None
    scan_error: str | None
    #: Lỗi của cả vòng chạy job (vd. DB), không phải của một job.
    jobs_error: str | None
    handlers: list[HandlerOut]
    #: Job tới lượt mà chưa chạy; ``waiting_since`` = lúc biết sự kiện cũ nhất. Quá 2 ngày thì bỏ.
    waiting: int
    waiting_since: datetime | None
    events_24h: list[EventCount]
    events: list[EventOut]
    #: Bỏ hẳn trong 7 ngày qua, mới → cũ.
    dead: list[JobOut]
    jobs: list[JobOut]


def router(scanner: EventScanner, runner: JobRunner, events: EventLogStore, jobs: JobLogStore,
           clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])

    @r.get("", response_model=OrchestratorView)
    def view() -> OrchestratorView:
        now = clock()
        at = scanner.scanned_at
        status = (SourceStatus.MISSING if at is None else
                  SourceStatus.HEALTHY if now - at <= STALE_AFTER else SourceStatus.STALE)
        waiting = runner.waiting(now)
        stuck = runner.stuck()
        return OrchestratorView(
            as_of=now, scan_status=status, scanned_at=at, scan_error=scanner.error,
            jobs_error=runner.error,
            handlers=[HandlerOut(job_type=h.job_type, version=h.version,
                                 stuck=h.job_type in stuck) for h in runner.handlers],
            waiting=len(waiting),
            waiting_since=waiting[0].event.known_at if waiting else None,
            events_24h=[EventCount(event_type=t, count=n)
                        for t, n in events.counts(as_of=now, since=now - DAY).items()],
            events=[EventOut(event_type=e.event_type, subject=e.subject,
                             occurred_at=e.occurred_at, known_at=e.known_at)
                    for e in events.newest(as_of=now, limit=SHOW)],
            dead=[JobOut(**vars(j)) for j in jobs.recent(
                since=now - DEAD_DAYS, limit=SHOW, state=JobState.DEAD)],
            jobs=[JobOut(**vars(j)) for j in jobs.recent(since=now - DEAD_DAYS, limit=SHOW)])

    return r
