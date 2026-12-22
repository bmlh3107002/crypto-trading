"""Biến động mạnh trong 15 phút (FAST-04, DEC-24), từ nến 5 phút công khai của MAINNET.

- Biên độ 15 phút = cao nhất / thấp nhất của 3 nến 5 phút liền nhau, đúng cách đã đo để chọn ngưỡng
  (nhật ký GĐ2, 2026-12-22). Đạt ngưỡng → chặn tới khi 30 phút liền không còn vượt.
- Có tính **nến đang chạy** để phát hiện trong vài giây thay vì chờ nến đóng: biên độ của nến đang
  chạy chỉ tăng dần tới giá trị lúc đóng, nên không sinh ra đợt chặn nào mà phép đo không có.
  Số này chỉ dùng để **chặn**, không lưu và không đưa vào phân tích.
- Mỗi lần đọc lấy đủ nến của cả khoảng giữ chặn → khởi động lại không quên đợt vừa qua.
- Thiếu, hỏng, hoặc quá ``STALE_AFTER`` không đọc được → "chưa biết", bên gọi phải chặn.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from crypto_trading.common.enums import SourceStatus
from crypto_trading.common.time import (
    EPOCH,
    Clock,
    floor_epoch_ms,
    from_epoch_ms,
    to_epoch_ms,
    utcnow,
)
from crypto_trading.ingestion.live import _num

log = logging.getLogger("crypto_trading.volatility")

#: DEC-24: biên độ 15 phút từ mức này trở lên → chặn cặp đó.
THRESHOLDS = {"BTCUSDT": Decimal("0.015"), "ETHUSDT": Decimal("0.02")}
HOLD = timedelta(minutes=30)
_MS = timedelta(milliseconds=1)
BAR, WINDOW = timedelta(minutes=5), 3
#: Nến đang chạy + đủ nến để xét lại cả khoảng ``HOLD``.
COUNT = HOLD // BAR + WINDOW + 1
TICK = 15.0
STALE_AFTER = timedelta(seconds=60)


class BarError(ValueError):
    """Nến không dùng được; thông điệp là mã ngắn, ghi log được."""


class BarSource(Protocol):
    def klines(self, symbol: str, interval: str, *, start_ms: int, end_ms: int,
               limit: int = ...) -> list[Any]: ...


@dataclass(frozen=True)
class Bar:
    open_time: datetime
    high: Decimal
    low: Decimal


def bar_open(now: datetime) -> datetime:
    return EPOCH + (now - EPOCH) // BAR * BAR


def parse_bars(rows: list[Any], start: datetime) -> list[Bar]:
    """Đúng ``COUNT`` nến liền nhau từ ``start``; được thiếu nến cuối (vừa sang nến mới, sàn chưa
    có). Sai bất cứ gì → ``BarError``: không xét trên dữ liệu thủng."""
    if len(rows) not in (COUNT - 1, COUNT):
        raise BarError("BAR_COUNT")
    out = []
    for i, r in enumerate(rows):
        try:
            t, close_ms = from_epoch_ms(r[0]), r[6]
            o, h, lo, c = (_num(r[k]) for k in (1, 2, 3, 4))
        except (TypeError, ValueError, IndexError, KeyError):
            raise BarError("BAD_BAR") from None
        if t != start + i * BAR or close_ms != r[0] + BAR // _MS - 1:
            raise BarError("BAR_TIME")
        if h < max(o, c) or lo > min(o, c):
            raise BarError("BAD_BAR")
        out.append(Bar(t, h, lo))
    return out


def last_burst(bars: list[Bar], threshold: Decimal) -> datetime | None:
    """Giờ đóng của nến gần nhất mà biên độ 15 phút tính tới nến đó đạt ngưỡng."""
    for i in range(len(bars) - 1, WINDOW - 2, -1):
        w = bars[i - WINDOW + 1:i + 1]
        if max(b.high for b in w) >= min(b.low for b in w) * (1 + threshold):
            return bars[i].open_time + BAR
    return None


@dataclass(frozen=True)
class Burst:
    """``until`` = ``None``: vẫn đang mạnh, chưa bắt đầu đếm 30 phút."""
    until: datetime | None


@dataclass(frozen=True)
class _State:
    bars: tuple[Bar, ...] = ()
    checked_at: datetime | None = None
    error: str | None = None


class VolatilityFeed:
    def __init__(self, source: BarSource, symbols: tuple[str, ...], *, clock: Clock = utcnow,
                 close: Callable[[], None] | None = None) -> None:
        self._source, self._clock, self._close = source, clock, close
        self._limits = {s: THRESHOLDS[s] for s in symbols}  # cặp chưa có ngưỡng → không chạy
        self._lock = threading.Lock()
        self._states = dict.fromkeys(symbols, _State())
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- đọc ---------------------------------------------------------------------------------

    def read(self, symbol: str) -> tuple[Burst | None, SourceStatus]:
        """``(None, HEALTHY)`` = biết chắc không có đợt nào. Khác ``HEALTHY`` = chưa biết."""
        now = self._clock()
        with self._lock:
            st = self._states.get(symbol, _State())
        if st.checked_at is None:
            return None, SourceStatus.MISSING
        if not timedelta(0) <= now - st.checked_at <= STALE_AFTER:
            return None, SourceStatus.STALE
        closed = last_burst(list(st.bars), self._limits[symbol])
        if closed is None or now >= closed + HOLD:
            return None, SourceStatus.HEALTHY
        return Burst(closed + HOLD if closed <= now else None), SourceStatus.HEALTHY

    # --- chạy --------------------------------------------------------------------------------

    def run_due(self) -> int:
        """Đọc sàn cho mọi cặp; trả số cặp đọc được. Không ném lỗi. Giãn nhịp khi 429 / 418 do
        ``RateGuard`` lo: lúc đó request không được gửi đi."""
        done = 0
        for symbol in self._limits:
            if self._stop.is_set():
                break
            now, error = self._clock(), None
            start = bar_open(now) - (COUNT - 1) * BAR
            try:
                rows = self._source.klines(symbol, "5m", start_ms=to_epoch_ms(start),
                                           end_ms=floor_epoch_ms(now), limit=COUNT)
                bars = tuple(parse_bars(rows, start))
                done += 1
            except Exception as e:  # noqa: BLE001 — luồng nền không được chết
                error = self._code(e)
            with self._lock:
                old = self._states[symbol]
                # Lỗi → giữ bản cũ tới khi quá ``STALE_AFTER``, không làm mới giờ.
                self._states[symbol] = _State(old.bars, old.checked_at, error) if error \
                    else _State(bars, now)
            if error != old.error:  # chỉ ghi khi đổi, không lặp mỗi 15 giây
                log.log(logging.WARNING if error else logging.INFO, "nến 5 phút",
                        extra={"symbol": symbol, "error": error})
        return done

    @staticmethod
    def _code(e: Exception) -> str:
        from binance_gateway.errors import GatewayError

        # Chỉ mã ngắn: thông điệp lỗi lạ có thể chứa URL, hoặc đổi mỗi lần.
        return str(e) if isinstance(e, GatewayError | BarError) else type(e).__name__

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-volatility", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._close is not None:
            self._close()
