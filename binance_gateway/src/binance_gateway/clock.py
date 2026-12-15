"""Đồng bộ giờ với server Binance (OPS-07, case 0-C18).

Đo: ghi giờ máy ``t0`` trước khi gọi ``/fapi/v1/time``, ``t1`` sau khi nhận; lệch =
``serverTime − (t0 + t1) / 2``. Khứ hồi quá lâu → số đo không đáng tin → coi như **chưa đo được**.

Chỉ cho ký request khi đã đo được, số đo còn mới và ``|lệch| ≤ max_skew``. Mọi trường hợp khác →
``ClockNotSyncedError`` (không ký). Timestamp ký = giờ máy + lệch đã đo.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from binance_gateway.errors import ClockNotSyncedError

DEFAULT_MAX_SKEW = timedelta(milliseconds=1000)
DEFAULT_MAX_RTT = timedelta(milliseconds=2000)
DEFAULT_MAX_AGE = timedelta(minutes=10)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _ms(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("datetime phải có timezone")
    return (dt.astimezone(UTC) - _EPOCH) // timedelta(milliseconds=1)


@dataclass(frozen=True)
class SkewSample:
    offset_ms: int  # server − máy
    rtt_ms: int
    measured_at: datetime


class ServerClock:
    def __init__(self, clock: Callable[[], datetime], *, max_skew: timedelta = DEFAULT_MAX_SKEW,
                 max_rtt: timedelta = DEFAULT_MAX_RTT,
                 max_age: timedelta = DEFAULT_MAX_AGE) -> None:
        self._clock = clock
        self.max_skew = max_skew
        self.max_rtt = max_rtt
        self.max_age = max_age
        self.sample: SkewSample | None = None
        self.last_error: str | None = "NOT_MEASURED"

    def record(self, t0: datetime, server_time_ms: object, t1: datetime) -> SkewSample | None:
        """Ghi một lần đo. Số đo hỏng → xóa số đo cũ (không dùng tiếp giá trị cũ)."""
        if isinstance(server_time_ms, bool) or not isinstance(server_time_ms, int) \
                or server_time_ms <= 0:
            self.sample, self.last_error = None, "BAD_SERVER_TIME"
            return None
        a, b = _ms(t0), _ms(t1)
        rtt = b - a
        if rtt < 0:
            self.sample, self.last_error = None, "LOCAL_CLOCK_WENT_BACKWARDS"
            return None
        if rtt > self.max_rtt // timedelta(milliseconds=1):
            self.sample, self.last_error = None, "RTT_TOO_HIGH"
            return None
        self.sample = SkewSample(server_time_ms - (a + b) // 2, rtt, t1)
        self.last_error = None
        return self.sample

    def status(self) -> str:
        if self.sample is None:
            return self.last_error or "NOT_MEASURED"
        if self._clock() - self.sample.measured_at > self.max_age:
            return "STALE"
        if abs(self.sample.offset_ms) > self.max_skew // timedelta(milliseconds=1):
            return "SKEW_TOO_HIGH"
        return "OK"

    def signing_allowed(self) -> bool:
        return self.status() == "OK"

    def timestamp_ms(self) -> int:
        st = self.status()
        if st != "OK":
            raise ClockNotSyncedError(f"CLOCK_{st}")
        sample = self.sample
        if sample is None:  # không thể xảy ra khi status OK; vẫn chặn cho chắc
            raise ClockNotSyncedError("CLOCK_NOT_MEASURED")
        return _ms(self._clock()) + sample.offset_ms
