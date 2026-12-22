"""Vòng nạp nến trong backend (ING-04) và trạng thái từng chuỗi nến (ING-12, phần nến).

- Nguồn cố định: dữ liệu **công khai của MAINNET** (DEC-12), kể cả khi ``CT_BINANCE_ENV=TESTNET``.
  Không có biến môi trường nào đổi được. Không cần khóa, không liên quan đường gửi lệnh.
- Mỗi ``TICK`` giây xem chuỗi nào **đến hạn**; không đến hạn thì không gửi request nào:
  có nến mới vừa đóng (chờ thêm ``SETTLE`` cho sàn chốt số, rồi hỏi lần hai sau ``CONFIRM``),
  chưa có nến, hoặc đến lượt thử vá khoảng thiếu (``GAP_RETRY``).
- Lỗi (mạng, 429, 418, DB) → dừng lượt đó, lùi 30 s nhân đôi, trần 15 phút. 418 → HALT do
  ``RateGuard``; sau đó guard chặn hết request nên vòng chạy không gửi gì nữa.
- Trạng thái tính **lúc đọc** theo giờ hiện tại: luồng nền chết → chuỗi tự thành ``STALE``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from crypto_trading.common.enums import BinanceEnv, SourceStatus, Timeframe
from crypto_trading.common.time import EPOCH, Clock, utcnow
from crypto_trading.contracts.candle import DELTAS
from crypto_trading.ingestion.candle_sync import (
    SETTLE,
    KlineSource,
    SyncError,
    SyncResult,
    sync_series,
)
from crypto_trading.ingestion.candles import Series
from crypto_trading.storage.candles import CandleStore

log = logging.getLogger("crypto_trading.candle_feed")

MARKET_ENV = BinanceEnv.MAINNET  # DEC-12
SYMBOLS = ("BTCUSDT", "ETHUSDT")  # DEC-02
HISTORY = timedelta(days=730)
TICK = 15.0
#: Đang có nến chờ hỏi lần hai → hỏi lại sau chừng này (``candle_sync.TRUST`` là hạn chót).
CONFIRM = 5.0
#: Nến đóng quá chừng này mà chưa có → STALE.
GRACE = timedelta(minutes=2)
GAP_RETRY = timedelta(hours=1)
BASE_RETRY = timedelta(seconds=30)
MAX_RETRY = timedelta(minutes=15)

ALL_SERIES = tuple(Series(MARKET_ENV, s, tf) for s in SYMBOLS for tf in Timeframe)


def expected_open(now: datetime, tf: Timeframe) -> datetime:
    """``open_time`` của nến đã đóng gần nhất tại ``now``."""
    d = DELTAS[tf]
    return EPOCH + ((now - EPOCH) // d - 1) * d


@dataclass(frozen=True)
class SeriesState:
    last_open: datetime | None = None
    missing: int = 0  # số khoảng thiếu
    synced_at: datetime | None = None
    error: str | None = None


@dataclass(frozen=True)
class SeriesView:
    symbol: str
    timeframe: Timeframe
    status: SourceStatus
    last_open: datetime | None
    missing: int
    synced_at: datetime | None
    error: str | None


def classify(st: SeriesState, tf: Timeframe, now: datetime) -> SourceStatus:
    if st.last_open is None:
        return SourceStatus.MISSING
    if st.last_open < expected_open(now - GRACE, tf):
        return SourceStatus.STALE
    return SourceStatus.INVALID if st.missing else SourceStatus.HEALTHY


class CandleFeed:
    def __init__(self, source: KlineSource, store: CandleStore, *,
                 series: tuple[Series, ...] = ALL_SERIES, history: timedelta = HISTORY,
                 clock: Clock = utcnow, close: Callable[[], None] | None = None) -> None:
        self._source, self._store, self._series = source, store, series
        self._history, self._clock, self._close = history, clock, close
        self._lock = threading.Lock()
        self._states = dict.fromkeys(series, SeriesState())
        self._loaded = False
        self._failures = 0
        self._retry_at: datetime | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._seen: dict[Series, Any] = {}  # nến vừa đóng, mới thấy một lần
        self._thread: threading.Thread | None = None

    # --- đọc ---------------------------------------------------------------------------------

    @property
    def views(self) -> list[SeriesView]:
        now = self._clock()
        with self._lock:
            states = dict(self._states)
        return [SeriesView(s.symbol, s.timeframe, classify(st, s.timeframe, now), st.last_open,
                           st.missing, st.synced_at, st.error) for s, st in states.items()]

    # --- chạy --------------------------------------------------------------------------------

    def _set(self, s: Series, st: SeriesState) -> None:
        with self._lock:
            self._states[s] = st

    def _load(self) -> None:
        """Sau khi khởi động lại: đọc nến đang có trong DB để Dashboard không báo "chưa có"."""
        for s in self._series:
            have = self._store.bounds(s)
            if have is not None:
                self._set(s, SeriesState(last_open=have[1], missing=len(self._store.missing(s))))
        self._loaded = True

    def _due(self, s: Series, now: datetime) -> bool:
        st = self._states[s]
        if st.synced_at is None or st.last_open is None:
            return True
        if st.last_open < expected_open(now - SETTLE, s.timeframe):
            return True
        return st.missing > 0 and now - st.synced_at >= GAP_RETRY

    def run_due(self) -> int:
        """Nạp các chuỗi đến hạn; trả số chuỗi đã nạp. Không bao giờ ném lỗi."""
        now = self._clock()
        if self._retry_at is not None and now < self._retry_at:
            return 0
        done, current = 0, None
        try:
            if not self._loaded:
                self._load()
            for s in self._series:
                if self._stop.is_set():
                    return done
                if not self._due(s, self._clock()):
                    continue
                current = s
                r = sync_series(self._source, self._store, s, history=self._history,
                                clock=self._clock, seen=self._seen)
                self._done(s, r)
                done += 1
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết vì một lần nạp
            self._failed(current, e)
            return done
        self._failures, self._retry_at = 0, None
        return done

    def _done(self, s: Series, r: SyncResult) -> None:
        self._set(s, SeriesState(r.last_open, len(r.missing), self._clock()))
        level = logging.INFO if r.complete and not (r.revised or r.quarantined) else logging.WARNING
        log.log(level, "nạp nến", extra={
            "symbol": s.symbol, "timeframe": s.timeframe.value, "accepted": r.accepted,
            "revised": r.revised, "quarantined": r.quarantined, "gaps": len(r.missing),
            "last_open": str(r.last_open)})

    def _failed(self, s: Series | None, e: Exception) -> None:
        from binance_gateway.errors import GatewayError

        # Chỉ mã ngắn: thông điệp lỗi lạ có thể chứa câu SQL / URL.
        code = str(e) if isinstance(e, GatewayError | SyncError) else type(e).__name__
        self._failures += 1
        wait = min(BASE_RETRY * 2 ** min(self._failures - 1, 10), MAX_RETRY)
        self._retry_at = self._clock() + wait
        for x in (s,) if s is not None else self._series:
            self._set(x, replace(self._states[x], error=code))
        log.warning("nạp nến lỗi", extra={"error": code, "retry_s": wait.total_seconds(),
                                          "symbol": s.symbol if s else None})

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_due()
            if self._wake.wait(CONFIRM if self._seen else TICK):
                # Vài chuỗi cùng đóng → nhiều lần báo trong lúc chờ, gộp thành một.
                self._stop.wait(SETTLE.total_seconds() + 0.5)
                self._wake.clear()

    def kick(self) -> None:
        """WebSocket báo có nến vừa đóng → xem ngay khi đủ ``SETTLE``, không đợi tới ``TICK``.
        REST chưa kịp có nến thì lượt sau thử lại như thường. Đang lùi vì lỗi thì vẫn chờ đủ."""
        self._wake.set()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-candle-feed", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._close is not None:
            self._close()
