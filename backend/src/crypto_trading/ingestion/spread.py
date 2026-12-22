"""Ghi chênh lệch mua / bán mỗi phút (ING-13) cho backtest tính chi phí thật (GĐ6).

Luồng WebSocket chỉ thêm mẫu vào bộ nhớ; luồng riêng ghi DB, nên DB chậm không làm nghẽn giá sống.
Phút tính theo **giờ sự kiện của sàn**, ghi khi phút đã xong + ``SETTLE`` (đủ cho tin trễ tối đa).
DB lỗi → giữ lại ghi sau, tối đa ``MAX_PENDING`` phút (bỏ phút cũ nhất, có log). Phút không có tin
thì không có dòng.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.ingestion.live import MAX_LAG, Quote
from crypto_trading.storage.market_facts import SpreadMinute, SpreadStore

log = logging.getLogger("crypto_trading.spread")

MINUTE = timedelta(minutes=1)
SETTLE = MAX_LAG + timedelta(seconds=2)
MAX_PENDING = 2880  # 1 ngày × 2 cặp
TICK = 5.0
_SIX = Decimal("0.000001")


class SpreadRecorder:
    def __init__(self, store: SpreadStore, env: BinanceEnv, *, clock: Clock = utcnow) -> None:
        self._store, self._env, self._clock = store, env, clock
        self._lock = threading.Lock()
        self._open: dict[tuple[str, datetime], list[Quote]] = {}
        self._done: list[SpreadMinute] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def add(self, symbol: str, q: Quote) -> None:
        with self._lock:
            self._open.setdefault((symbol, q.at.replace(second=0, microsecond=0)), []).append(q)

    def flush(self) -> int:
        """Ghi các phút đã xong. Trả số phút đã ghi; lỗi DB → 0, giữ lại cho lần sau."""
        now = self._clock()
        with self._lock:
            ready = sorted((k for k in self._open if k[1] + MINUTE + SETTLE <= now),
                           key=lambda k: k[1])
            taken = [(k, self._open.pop(k)) for k in ready]
        for (symbol, minute), qs in taken:
            bps = [q.spread_bps for q in qs]
            self._done.append(SpreadMinute(
                symbol, minute, len(qs), (sum(bps) / len(bps)).quantize(_SIX),
                median(bps).quantize(_SIX), max(bps).quantize(_SIX), qs[-1].bid, qs[-1].ask))
        if len(self._done) > MAX_PENDING:
            log.error("bỏ bớt chênh lệch chưa ghi được",
                      extra={"dropped": len(self._done) - MAX_PENDING})
            self._done = self._done[-MAX_PENDING:]
        if not self._done:
            return 0
        try:
            self._store.write(self._env, self._done, now)
        except Exception as e:  # noqa: BLE001 — giữ lại, thử lần sau
            log.warning("chưa ghi được chênh lệch", extra={"error_type": type(e).__name__,
                                                            "pending": len(self._done)})
            return 0
        n, self._done = len(self._done), []
        return n

    def _loop(self) -> None:
        while not self._stop.wait(TICK):
            self.flush()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-spread", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self.flush()
