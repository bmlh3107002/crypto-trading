"""Luồng nền của bộ điều phối: ghi nhật ký sự kiện (ORC-01) rồi chạy job (ORC-02). DB lỗi → nhịp sau
quét lại từ mốc cũ, không mất gì."""

from __future__ import annotations

import logging
import threading
from collections import Counter
from datetime import datetime

from crypto_trading.common.time import Clock, utcnow
from crypto_trading.orchestrator.jobs import JobRunner
from crypto_trading.storage.event_log import EventLogStore

log = logging.getLogger("crypto_trading.events")

TICK = 10.0


class EventScanner:
    def __init__(self, store: EventLogStore, jobs: JobRunner, *,
                 clock: Clock = utcnow) -> None:
        self._store, self._jobs, self._clock = store, jobs, clock
        self.error: str | None = None
        #: Lần quét xong gần nhất.
        self.scanned_at: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> int:
        """Một nhịp quét; trả số sự kiện mới. Không ném lỗi."""
        error, new = None, []
        try:
            now = self._clock()
            new = self._store.scan(now)
            self.scanned_at = now
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            error = type(e).__name__  # thông điệp có thể chứa câu SQL
        if error != self.error:  # chỉ ghi khi đổi, không lặp mỗi nhịp
            log.log(logging.ERROR if error else logging.INFO, "quét sự kiện",
                    extra={"error_type": error})
            self.error = error
        if new:
            log.info("sự kiện mới", extra={"counts": dict(Counter(e.event_type.value
                                                                  for e in new))})
        return len(new)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._jobs.run_once()
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-events", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._jobs.stop()
        if self._thread is not None:
            self._thread.join(timeout)
