"""Ghi mỗi lần bắt đầu / hết chặn mở lệnh mới (FAST-07) để sau này giải thích và kiểm lại.

Luồng riêng xem cổng mỗi ``TICK`` giây và chỉ ghi khi **đổi**. Chỉ là nhật ký: cổng vẫn tự tính lúc
được hỏi, không đọc từ đây; luồng này chết thì việc chặn không đổi. Lần chặn ngắn hơn ``TICK`` có
thể không được ghi. DB lỗi → giữ trong bộ nhớ, ghi sau với đúng giờ đã thấy.
"""

from __future__ import annotations

import logging
import threading

from crypto_trading.common.ids import new_id
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.safety.entry_gate import EntryBlock, EntryGate
from crypto_trading.storage.block_log import BLOCKED, CLEARED, START, BlockLogStore, LogRow

log = logging.getLogger("crypto_trading.block_recorder")

TICK = 2.0
MAX_PENDING = 5000


class BlockRecorder:
    def __init__(self, gate: EntryGate, store: BlockLogStore, *, clock: Clock = utcnow) -> None:
        self._gate, self._store, self._clock = gate, store, clock
        self._current: dict[EntryBlock, None] = {}
        self._pending: list[LogRow] = []
        self._started = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def unsaved(self) -> int:
        """Số dòng chưa ghi được vào DB."""
        return len(self._pending)

    def _row(self, kind: str, b: EntryBlock | None = None) -> LogRow:
        if b is None:
            return LogRow(new_id("eb"), self._clock(), kind)
        return LogRow(new_id("eb"), self._clock(), kind, b.reason.value, b.symbol,
                      b.event.value if b.event else None, b.until)

    def run_once(self) -> int:
        """So với lần trước, ghi phần đổi; trả số dòng đã ghi. Không ném lỗi."""
        if not self._started:
            self._pending.append(self._row(START))
            self._started = True
        now = dict.fromkeys(self._gate.blocks())
        self._pending += [self._row(CLEARED, b) for b in self._current if b not in now]
        self._pending += [self._row(BLOCKED, b) for b in now if b not in self._current]
        self._current = now
        if len(self._pending) > MAX_PENDING:
            log.error("bỏ bớt nhật ký chặn chưa ghi được",
                      extra={"dropped": len(self._pending) - MAX_PENDING})
            self._pending = self._pending[-MAX_PENDING:]
        if not self._pending:
            return 0
        try:
            self._store.write(self._pending)
        except Exception as e:  # noqa: BLE001 — giữ lại, ghi lần sau
            log.warning("chưa ghi được nhật ký chặn", extra={"error_type": type(e).__name__,
                                                             "pending": len(self._pending)})
            return 0
        n, self._pending = len(self._pending), []
        return n

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-block-log", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
