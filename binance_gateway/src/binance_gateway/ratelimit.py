"""Theo dõi weight và xử lý 429 / 418.

Tài liệu (General Info, đọc 2026-12-15): mọi response có header
``X-MBX-USED-WEIGHT-(intervalNum)(intervalLetter)``; 429 = vượt giới hạn, "obligation ... to back
off"; 418 = IP bị tự động cấm vì tiếp tục gửi sau 429, cấm "from 2 minutes to 3 days".
Đo thật 2026-12-15: header viết thường ``x-mbx-used-weight-1m``; giới hạn ``REQUEST_WEIGHT``
1 phút = 2400 (mainnet), 6000 (testnet) theo ``exchangeInfo.rateLimits``. Tài liệu **không** nói
về ``Retry-After`` → có thì dùng, không có thì lùi theo mặc định.

Quy tắc (mặc định an toàn):
- Giới hạn chưa biết → dùng ``UNKNOWN_LIMIT`` = 1200 (thấp hơn cả hai môi trường).
- Weight đã dùng ≥ ``threshold`` × giới hạn → không gửi request mới tới hết phút.
- 429 → lùi lại ``Retry-After`` hoặc 60 s, nhân đôi mỗi lần 429 liên tiếp (trần 15 phút).
- 418 → cấm vĩnh viễn trong tiến trình (``banned``); không bao giờ tự gỡ, kể cả khi đã qua
  ``banned_until``: giờ đó chỉ để **hiện cho người dùng**.

Thời hạn cấm (đọc lại tài liệu 2026-12-23) có hai chỗ, đều không chắc cho Futures:
- Câu báo lỗi -1003: "Way too many requests; IP banned until %s." Tài liệu **không nói đơn vị** của
  ``%s``. Chỉ nhận số 13 chữ số mà khi hiểu là mili giây thì rơi vào 3 ngày tới; khác → không biết.
- Header ``Retry-After``: tài liệu Spot nói là số giây tới khi hết cấm; tài liệu Futures không nhắc.
Có cả hai → lấy giờ muộn hơn. Không có → ``None``, không đoán.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from binance_gateway.errors import IpBannedError, RateLimitedError

UNKNOWN_LIMIT = 1200
DEFAULT_THRESHOLD = 0.8
BASE_BACKOFF = timedelta(seconds=60)
MAX_BACKOFF = timedelta(minutes=15)
MAX_BAN = timedelta(days=3)  # "from 2 minutes to 3 days"
BAN_SLACK = timedelta(minutes=1)  # đồng hồ máy có thể chậm hơn sàn một chút
_BANNED_UNTIL = re.compile(r"\bbanned until (\d{13})\b", re.IGNORECASE)
_HEADER = re.compile(r"^x-mbx-used-weight-1m$", re.IGNORECASE)


def _retry_after(headers: Mapping[str, str]) -> timedelta | None:
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                secs = int(v)
            except (TypeError, ValueError):
                return None
            return timedelta(seconds=secs) if 0 < secs <= 3 * 24 * 3600 else None
    return None


def ban_end(now: datetime, headers: Mapping[str, str], message: str = "") -> datetime | None:
    """Giờ hết cấm theo phản hồi 418; ``None`` = sàn không nói, hoặc nói không hiểu được."""
    ends = []
    wait = _retry_after(headers)
    if wait is not None:
        ends.append(now + wait)
    found = _BANNED_UNTIL.search(message)
    if found is not None:
        at = datetime.fromtimestamp(int(found.group(1)) / 1000, UTC)
        if now < at <= now + MAX_BAN + BAN_SLACK:
            ends.append(at)
    return max(ends, default=None)


class RateGuard:
    def __init__(self, clock: Callable[[], datetime], *, threshold: float = DEFAULT_THRESHOLD,
                 on_ban: Callable[[], None] | None = None) -> None:
        if not 0 < threshold <= 1:
            raise ValueError("threshold phải trong (0, 1]")
        self._clock = clock
        self._threshold = threshold
        self._on_ban = on_ban
        self._lock = threading.Lock()
        self.limit_1m: int | None = None
        self.used_1m: int | None = None
        self._used_at: datetime | None = None
        self._backoff_until: datetime | None = None
        self._consecutive_429 = 0
        self.banned = False
        #: Giờ hết cấm theo lời sàn (UTC); ``None`` = chưa bị cấm hoặc không biết. Không tự gỡ cấm.
        self.banned_until: datetime | None = None
        #: Đã từng được trả lời bình thường (không phải 429 / 418).
        self.answered = False

    @property
    def limited(self) -> bool:
        """Đang bị 429 (chỉ để báo tin): còn trong thời gian lùi, hoặc lùi rồi thử lại vẫn 429. Một
        lần 429 lẻ đã lùi xong mà chưa ai hỏi lại thì không tính."""
        now = self._clock()
        with self._lock:
            return self._consecutive_429 >= 2 or (
                self._consecutive_429 == 1 and self._backoff_until is not None
                and now < self._backoff_until)

    # --- cấu hình từ exchangeInfo ------------------------------------------------------------

    def learn_limits(self, rate_limits: object) -> None:
        """Đọc giới hạn ``REQUEST_WEIGHT`` 1 phút từ ``exchangeInfo.rateLimits``. Dữ liệu lạ →
        giữ nguyên (không đoán)."""
        if not isinstance(rate_limits, list):
            return
        for r in rate_limits:
            if (isinstance(r, dict) and r.get("rateLimitType") == "REQUEST_WEIGHT"
                    and r.get("interval") == "MINUTE" and r.get("intervalNum") == 1
                    and isinstance(r.get("limit"), int) and not isinstance(r.get("limit"), bool)
                    and r["limit"] > 0):
                with self._lock:
                    self.limit_1m = r["limit"]

    # --- trước khi gửi -----------------------------------------------------------------------

    def before_request(self, weight: int = 1, *, urgent: bool = False) -> None:
        """``urgent``: việc bảo vệ vị thế (GĐ9) được dùng tới hết giới hạn thật thay vì dừng ở
        ``threshold``. Lệnh cấm và thời gian lùi vẫn áp dụng."""
        now = self._clock()
        with self._lock:
            if self.banned:
                raise IpBannedError("IP_BANNED")
            if self._backoff_until is not None and now < self._backoff_until:
                raise RateLimitedError("BACKING_OFF")
            limit = self.limit_1m or UNKNOWN_LIMIT
            used = self._current_used(now)
            if used + weight > limit * (1 if urgent else self._threshold):
                raise RateLimitedError("NEAR_WEIGHT_LIMIT")

    def _current_used(self, now: datetime) -> int:
        # Weight tính theo phút; số đo của phút trước không còn hiệu lực sang phút sau.
        if self.used_1m is None or self._used_at is None:
            return 0
        same_minute = now.replace(second=0, microsecond=0) == self._used_at.replace(
            second=0, microsecond=0)
        return self.used_1m if same_minute else 0

    # --- sau khi nhận ------------------------------------------------------------------------

    def after_response(self, status: int, headers: Mapping[str, str], message: str = "") -> None:
        """``message``: câu báo lỗi của sàn khi 418, chỉ để đọc giờ hết cấm. Câu này có thể chứa địa
        chỉ IP: không giữ lại, không ghi log."""
        now = self._clock()
        ban = False
        with self._lock:
            for k, v in headers.items():
                if _HEADER.match(k):
                    try:
                        self.used_1m = int(v)
                        self._used_at = now
                    except (TypeError, ValueError):
                        pass
            if status == 418:
                until = ban_end(now, headers, message)
                if until is not None and (self.banned_until is None or until > self.banned_until):
                    self.banned_until = until
                self.banned = True
                ban = True
            elif status == 429:
                self._consecutive_429 += 1
                wait = _retry_after(headers) or min(
                    BASE_BACKOFF * (2 ** (self._consecutive_429 - 1)), MAX_BACKOFF)
                self._backoff_until = now + wait
            else:
                self._consecutive_429 = 0
                self.answered = True
        if ban and self._on_ban is not None:
            self._on_ban()
