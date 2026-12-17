"""Theo dõi đồng hồ (OPS-07, case 0-C17, 0-C18).

Hai số đo, chạy ở luồng nền (5 phút / lần khi ổn, 1 phút / lần khi có vấn đề):

1. **Đồng hồ máy** so với giờ chuẩn: header ``Date`` của vài máy chủ HTTPS lớn, lấy **trung vị**
   (cần ≥ 3 nguồn). ``Date`` chỉ chính xác tới giây và bị cắt xuống → cộng 0,5 s, sai số ~±1 s,
   nên ngưỡng 2 s chỉ để **cảnh báo** (``WARN``). Không đo được → ``UNKNOWN`` (cảnh báo, không
   bao giờ coi là OK).
2. **Lệch với server Binance** (``/fapi/v1/time``, trừ nửa khứ hồi — ``binance_gateway.clock``).
   Đây là số quyết định việc **ký request**: ``|lệch| > CT_MAX_SERVER_SKEW_MS`` (mặc định
   1.000 ms), khứ hồi > 2 s, số đo cũ > 10 phút, hoặc đo lỗi → ``signing_allowed = False``.
   GĐ0 chưa có request ghi; cờ này để GĐ9 dùng và để Dashboard báo ngay từ bây giờ.

Request Binance đi qua ``RateGuard`` **dùng chung** với kiểm khóa: 418 ở bất kỳ đâu → HALT, và sau
418 không gửi thêm request nào tới host đó (gửi tiếp khi bị cấm làm Binance kéo dài lệnh cấm).

Nguồn: gold_trading@72b7dd2 ``ops/clock.py`` (``measure_offset``, trung vị ≥ 3 nguồn, +0,5 s).
Khác: bỏ trạng thái ``BLOCKED`` (> 30 s ngừng nhận nến) — GĐ0 chưa nhận nến; GĐ1 quyết định khi
làm ingest. Thêm phần lệch với server Binance.
"""

from __future__ import annotations

import logging
import statistics
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Literal

import httpx

from crypto_trading.common.time import Clock, utcnow

if TYPE_CHECKING:
    from binance_gateway.client import BinanceReadClient

log = logging.getLogger("crypto_trading.clock")

HOST_SOURCES = (
    "https://www.google.com/",
    "https://www.cloudflare.com/",
    "https://www.microsoft.com/",
    "https://www.apple.com/",
    "https://www.amazon.com/",
)
HOST_WARN_S = 2.0
HOST_MIN_SOURCES = 3
HOST_MAX_RTT_S = 5.0
INTERVAL_OK_S = 300.0
INTERVAL_BAD_S = 60.0

SKEW_VAR = "CT_MAX_SERVER_SKEW_MS"
DEFAULT_MAX_SKEW_MS = 1000
#: Chỉ cho **siết** ngưỡng: > 1.000 ms không được (recvWindow mặc định 5.000 ms của Binance còn rộng
#: hơn nhiều, nhưng lệch giờ lớn = point-in-time sai). < 100 ms dễ chặn nhầm vì khứ hồi.
MIN_MAX_SKEW_MS = 100

HostState = Literal["OK", "WARN", "UNKNOWN"]
BinanceClockState = Literal[
    "OK", "SKEW_TOO_HIGH", "STALE", "NOT_MEASURED", "RTT_TOO_HIGH", "BAD_SERVER_TIME",
    "LOCAL_CLOCK_WENT_BACKWARDS", "UNREACHABLE", "RATE_LIMITED", "IP_BANNED",
]
_SERVER_CLOCK_STATES = frozenset({
    "OK", "SKEW_TOO_HIGH", "STALE", "NOT_MEASURED", "RTT_TOO_HIGH", "BAD_SERVER_TIME",
    "LOCAL_CLOCK_WENT_BACKWARDS",
})


class ClockConfigError(RuntimeError):
    pass


def load_max_server_skew(env: Mapping[str, str]) -> timedelta:
    raw = env.get(SKEW_VAR)
    if raw is None or raw == "":
        return timedelta(milliseconds=DEFAULT_MAX_SKEW_MS)
    if not raw.isascii() or not raw.isdigit():
        raise ClockConfigError(f"{SKEW_VAR} phải là số nguyên mili-giây")
    ms = int(raw)
    if not MIN_MAX_SKEW_MS <= ms <= DEFAULT_MAX_SKEW_MS:
        raise ClockConfigError(
            f"{SKEW_VAR} phải trong [{MIN_MAX_SKEW_MS}, {DEFAULT_MAX_SKEW_MS}] (chỉ được siết)")
    return timedelta(milliseconds=ms)


# --- đồng hồ máy ---------------------------------------------------------------------------------


def classify_host(offset_s: float | None) -> HostState:
    if offset_s is None:
        return "UNKNOWN"
    return "WARN" if abs(offset_s) > HOST_WARN_S else "OK"


def measure_host_offset(client: httpx.Client, sources: tuple[str, ...] = HOST_SOURCES,
                        now: Callable[[], float] = time.time) -> tuple[float | None, int]:
    """(độ lệch trung vị tính bằng giây, số nguồn đo được). Lệch = giờ máy − giờ chuẩn."""
    offsets: list[float] = []
    for url in sources:
        try:
            t0 = now()
            resp = client.head(url, follow_redirects=False)
            t1 = now()
            raw = resp.headers.get("date")
            if not raw:
                continue
            server = parsedate_to_datetime(raw).timestamp() + 0.5
        except (httpx.HTTPError, ValueError, TypeError, OverflowError, IndexError) as e:
            log.info("không đo được đồng hồ", extra={"source": url, "error_type": type(e).__name__})
            continue
        if t1 < t0 or t1 - t0 > HOST_MAX_RTT_S:
            continue  # phản hồi quá chậm / giờ máy nhảy lùi: điểm giữa không đáng tin
        offsets.append((t0 + t1) / 2 - server)
    if len(offsets) < HOST_MIN_SOURCES:
        return None, len(offsets)
    return statistics.median(offsets), len(offsets)


# --- ảnh chụp -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ClockSnapshot:
    host_state: HostState
    host_offset_s: float | None
    host_sources: int
    host_measured_at: datetime | None
    binance_state: BinanceClockState
    binance_offset_ms: int | None
    binance_rtt_ms: int | None
    binance_measured_at: datetime | None
    max_server_skew_ms: int

    @property
    def signing_allowed(self) -> bool:
        return self.binance_state == "OK"


class ClockMonitor:
    """Chạy hai số đo ở luồng nền. ``snapshot`` tính tại lúc đọc (số đo Binance quá 10 phút →
    ``STALE`` kể cả khi luồng nền đã chết)."""

    def __init__(self, fapi: BinanceReadClient | None, *, host_client: httpx.Client | None = None,
                 host_sources: tuple[str, ...] = HOST_SOURCES,
                 now: Callable[[], float] = time.time, clock: Clock = utcnow) -> None:
        self._fapi = fapi
        self._host_client = host_client
        self._host_sources = host_sources
        self._now = now
        self._clock = clock
        self._lock = threading.Lock()
        self._host: tuple[float | None, int, datetime | None] = (None, 0, None)
        self._binance_error: BinanceClockState | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_logged: tuple[str, str] | None = None

    # --- đo ----------------------------------------------------------------------------------

    def check_host(self) -> None:
        client = self._host_client or httpx.Client(timeout=5.0)
        try:
            offset, n = measure_host_offset(client, self._host_sources, self._now)
        finally:
            if self._host_client is None:
                client.close()
        with self._lock:
            self._host = (None if offset is None else round(offset, 2), n, self._clock())

    def check_binance(self) -> None:
        if self._fapi is None:
            with self._lock:
                self._binance_error = "NOT_MEASURED"
            return
        from binance_gateway.errors import GatewayError, IpBannedError, RateLimitedError

        error: BinanceClockState | None = None
        try:
            self._fapi.sync_time()
        except IpBannedError:
            error = "IP_BANNED"
        except RateLimitedError:
            error = "RATE_LIMITED"
        except GatewayError as e:
            log.warning("không đo được giờ server Binance", extra={"error": e.code})
            error = "UNREACHABLE"
        with self._lock:
            self._binance_error = error

    def check(self) -> ClockSnapshot:
        for fn in (self.check_host, self.check_binance):
            try:
                fn()
            except Exception as e:  # noqa: BLE001 — luồng nền không được chết vì một lần đo
                log.error("đo đồng hồ lỗi bất ngờ", extra={"error_type": type(e).__name__})
                if fn == self.check_binance:
                    with self._lock:
                        self._binance_error = "UNREACHABLE"
        snap = self.snapshot
        key = (snap.host_state, snap.binance_state)
        if key != self._last_logged:
            ok = key == ("OK", "OK")
            log.log(logging.INFO if ok else logging.WARNING, "đồng hồ",
                    extra={"host_state": snap.host_state, "host_offset_s": snap.host_offset_s,
                           "binance_state": snap.binance_state,
                           "binance_offset_ms": snap.binance_offset_ms})
            self._last_logged = key
        return snap

    # --- đọc ---------------------------------------------------------------------------------

    @property
    def snapshot(self) -> ClockSnapshot:
        with self._lock:
            offset, n, at = self._host
            error = self._binance_error
        sc = self._fapi.server_clock if self._fapi is not None else None
        # Đọc ``sample`` MỘT lần (luồng nền có thể thay nó bất cứ lúc nào) rồi tự tính trạng thái
        # từ bản đọc đó — không gọi ``sc.status()`` (đọc ``sample`` hai lần, có thể lệch nhau).
        sample = sc.sample if sc is not None else None
        max_ms = (sc.max_skew // timedelta(milliseconds=1) if sc is not None
                  else DEFAULT_MAX_SKEW_MS)
        state: BinanceClockState
        if error is not None:
            state = error
        elif sc is None:
            state = "NOT_MEASURED"
        elif sample is None:
            last = sc.last_error
            state = last if last in _SERVER_CLOCK_STATES else "NOT_MEASURED"  # type: ignore[assignment]
        elif self._clock() - sample.measured_at > sc.max_age:
            state = "STALE"
        elif abs(sample.offset_ms) > max_ms:
            state = "SKEW_TOO_HIGH"
        else:
            state = "OK"
        return ClockSnapshot(
            host_state=classify_host(offset), host_offset_s=offset, host_sources=n,
            host_measured_at=at, binance_state=state,
            binance_offset_ms=sample.offset_ms if sample is not None else None,
            binance_rtt_ms=sample.rtt_ms if sample is not None else None,
            binance_measured_at=sample.measured_at if sample is not None else None,
            max_server_skew_ms=max_ms,
        )

    # --- luồng nền ---------------------------------------------------------------------------

    def _loop(self) -> None:
        while True:
            snap = self.check()
            ok = snap.host_state == "OK" and snap.binance_state == "OK"
            if self._stop.wait(INTERVAL_OK_S if ok else INTERVAL_BAD_S):
                return

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="ct-clock", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        if self._fapi is not None:
            self._fapi.close()
