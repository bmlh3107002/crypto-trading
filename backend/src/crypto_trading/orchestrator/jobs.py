"""Job chạy theo sự kiện (ORC-02). Thiết kế: ``docs/thiet-ke/03-job.md``.

Job = một sự kiện + một bộ xử lý (đúng phiên bản). Không có dòng "đang chờ": việc cần chạy được
**tính** từ nhật ký sự kiện và ``job_log`` mỗi nhịp (``plan``), nên khởi động lại không có gì để
khôi phục.

Nguồn: gold_trading@72b7dd2 ``orchestrator/dispatcher.py`` (thử lại, hạn giờ, chỉ chạy cái mới
nhất). Khác: không giữ trạng thái trong RAM; bộ xử lý treo không treo cả vòng; kết quả nằm cùng
dòng ``SUCCEEDED``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum, unique
from typing import Any

from crypto_trading.common.time import Clock, utcnow
from crypto_trading.orchestrator.events import Event

log = logging.getLogger("crypto_trading.jobs")

#: Chỉ xét sự kiện biết trong chừng này. Cũ hơn mà chưa chạy → bỏ, không chạy trên việc đã nguội.
LOOKBACK = timedelta(days=2)
MAX_RESULT = 16 * 1024
DEADLINE_EXCEEDED, INTERRUPTED = "DEADLINE_EXCEEDED", "INTERRUPTED"


@unique
class JobState(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"  # còn được thử lại
    DEAD = "DEAD"  # hết lượt, hoặc lỗi không thử lại


@dataclass(frozen=True)
class Handler:
    """``run(event, now)`` chỉ **tính và trả kết quả** (dict JSON), không tự ghi đâu cả: kết quả quá
    hạn bị bỏ, và một job có thể chạy lại sau khi backend tắt giữa chừng.

    ``latest_only``: mỗi nhóm chỉ chạy cho sự kiện biết sau cùng (``group``; mặc định mỗi chủ thể
    một nhóm). Bộ xử lý loại này phải đọc dữ liệu tại ``now`` hoặc tại lúc biết sự kiện, sự kiện chỉ
    là cái cớ để chạy."""
    job_type: str
    version: str
    wants: Callable[[Event], bool]
    run: Callable[[Event, datetime], dict[str, Any]]
    latest_only: bool = False
    group: Callable[[Event], str] = lambda e: e.subject
    deadline: timedelta = timedelta(seconds=30)
    max_attempts: int = 3
    retry_base: timedelta = timedelta(seconds=10)
    retry_cap: timedelta = timedelta(minutes=5)
    fatal: tuple[type[BaseException], ...] = ()  # lỗi thử lại cũng vô ích → DEAD ngay

    def __post_init__(self) -> None:
        for v, limit in ((self.job_type, 32), (self.version, 32)):
            if not v or len(v) > limit or "|" in v:
                raise ValueError("job_type / version không hợp lệ")
        if self.max_attempts < 1 or self.deadline <= timedelta(0):
            raise ValueError("max_attempts / deadline không hợp lệ")

    def backoff(self, failures: int) -> timedelta:
        return min(self.retry_base * 2 ** min(failures - 1, 20), self.retry_cap)


@dataclass(frozen=True)
class JobRow:
    job_id: str
    event_id: str
    job_type: str
    version: str
    state: JobState
    attempt: int
    at: datetime
    error_code: str | None = None
    result: dict[str, Any] | None = None


@dataclass(frozen=True)
class Due:
    handler: Handler
    event: Event
    attempt: int  # số lần đã chạy
    interrupted: bool = False  # lần cuối dở dang: ghi nhận lỗi trước, chưa chạy lại ngay


def job_id(event: Event, h: Handler) -> str:
    raw = f"{event.event_id}|{h.job_type}|{h.version}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def plan(events: Iterable[Event], last: Mapping[str, JobRow], handlers: Sequence[Handler],
         now: datetime) -> list[Due]:
    """Việc cần làm lúc ``now``, theo thứ tự biết sự kiện. ``last``: dòng mới nhất của từng job.

    ``RUNNING`` thấy ở đây luôn là dở dang: chỉ có một bộ chạy, và nó không gọi ``plan`` khi đang
    chạy job."""
    out: list[Due] = []
    events = sorted(events, key=lambda e: e.order_key)
    for h in handlers:
        wanted = [e for e in events if h.wants(e)]
        if h.latest_only:
            wanted = list({h.group(e): e for e in wanted}.values())
        for e in wanted:
            row = last.get(job_id(e, h))
            if row is None:
                out.append(Due(h, e, 0))
            elif row.state is JobState.RUNNING:
                out.append(Due(h, e, row.attempt, interrupted=True))
            elif row.state is JobState.FAILED and not (
                    # Giờ máy lùi lại → không chờ theo giờ sai.
                    timedelta(0) <= now - row.at < h.backoff(row.attempt)):
                out.append(Due(h, e, row.attempt))
    return sorted(out, key=lambda d: (d.event.order_key, d.handler.job_type))


class JobRunner:
    """Chạy lần lượt từng job. ``store``: ``storage.job_log.JobLogStore``; ``events``:
    ``storage.event_log.EventLogStore``."""

    def __init__(self, store, events, handlers: Sequence[Handler], *,
                 clock: Clock = utcnow) -> None:
        if len({h.job_type for h in handlers}) != len(handlers):
            raise ValueError("trùng job_type")
        self._store, self._events, self.handlers = store, events, tuple(handlers)
        self._clock = clock
        self._stuck: dict[str, threading.Thread] = {}
        self.error: str | None = None
        self._stop = threading.Event()

    def stop(self) -> None:
        """Không bắt đầu job mới."""
        self._stop.set()

    def waiting(self, now: datetime) -> list[Due]:
        """Job tới lượt chạy lúc ``now``, theo thứ tự biết sự kiện (chưa tới giờ thử lại: không
        tính)."""
        if not self.handlers:
            return []
        events = self._events.read(as_of=now, since=now - LOOKBACK)
        last = self._store.latest([e.event_id for e in events])
        return plan(events, last, self.handlers, now)

    def stuck(self) -> set[str]:
        """Loại job có lần chạy quá hạn mà vẫn chưa xong."""
        return {k for k, t in list(self._stuck.items()) if t.is_alive()}

    def run_once(self) -> int:
        """Một nhịp; trả số lần chạy. Không ném lỗi."""
        if not self.handlers:
            return 0
        error, ran = None, 0
        try:
            for due in self.waiting(self._clock()):
                if self._stop.is_set():
                    break
                ran += self._one(due)
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết; nhịp sau tính lại
            error = type(e).__name__  # thông điệp có thể chứa câu SQL
        if error != self.error:
            log.log(logging.ERROR if error else logging.INFO, "vòng chạy job",
                    extra={"error_type": error})
            self.error = error
        return ran

    def _one(self, due: Due) -> int:
        h = due.handler
        if due.interrupted:
            self._failed(due, due.attempt, INTERRUPTED)
            return 0
        # Lần trước quá hạn mà vẫn chưa xong → không chạy chồng thêm.
        if (t := self._stuck.get(h.job_type)) is not None:
            if t.is_alive():
                return 0
            del self._stuck[h.job_type]
        attempt, now = due.attempt + 1, self._clock()
        if not self._write(due, JobState.RUNNING, attempt, now):
            return 0
        done: list[dict[str, Any] | BaseException] = []

        def work() -> None:
            try:
                result = h.run(due.event, now)
                if not isinstance(result, dict):
                    raise TypeError("kết quả phải là dict")
                if len(json.dumps(result, allow_nan=False)) > MAX_RESULT:
                    raise ValueError("kết quả quá lớn")
                done.append(result)
            except BaseException as e:  # noqa: BLE001 — mọi lỗi đều thành mã ngắn
                done.append(e)

        t = threading.Thread(target=work, name=f"ct-job-{h.job_type}", daemon=True)
        t.start()
        t.join(h.deadline.total_seconds())
        if t.is_alive():
            self._stuck[h.job_type] = t
            self._failed(due, attempt, DEADLINE_EXCEEDED)
        elif isinstance(got := done[0], BaseException):
            self._failed(due, attempt, type(got).__name__, fatal=isinstance(got, h.fatal))
        else:
            self._write(due, JobState.SUCCEEDED, attempt, self._clock(), result=got)
        return 1

    def _failed(self, due: Due, attempt: int, code: str, *, fatal: bool = False) -> None:
        dead = fatal or attempt >= due.handler.max_attempts
        self._write(due, JobState.DEAD if dead else JobState.FAILED, attempt, self._clock(),
                    error=code[:64])
        log.log(logging.ERROR if dead else logging.WARNING, "job hỏng", extra={
            "job_type": due.handler.job_type, "subject": due.event.subject, "attempt": attempt,
            "error_type": code[:64], "dead": dead})

    def _write(self, due: Due, state: JobState, attempt: int, at: datetime, *,
               error: str | None = None, result: dict[str, Any] | None = None) -> bool:
        h = due.handler
        return self._store.write(JobRow(job_id(due.event, h), due.event.event_id, h.job_type,
                                        h.version, state, attempt, at, error, result))
