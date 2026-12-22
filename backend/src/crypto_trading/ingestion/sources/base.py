"""Phần chung của nguồn chính thức (ING-10, ING-11): tải trang có giới hạn, lỗi mang mã ngắn."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from crypto_trading.common.enums import EconomicEvent
from crypto_trading.common.secrets import error_code_for_exception, error_code_for_http

ET = ZoneInfo("America/New_York")
MAX_BYTES = 5 * 1024 * 1024
#: Tổng thời gian một trang (httpx chỉ giới hạn từng lần đọc → trang nhỏ giọt có thể treo mãi).
MAX_TIME = 60.0
#: Tên chung, không mang thông tin người dùng.
USER_AGENT = "calendar-client/1.0"

MONTHS = {m: i for i, m in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"), start=1)}


class SourceError(Exception):
    """Không tải được. Mang mã ngắn, không bao giờ kèm thông điệp gốc."""


class SourceInvalid(SourceError):
    """Tải được nhưng nội dung không đúng dạng đã biết → cả lần tải bị bỏ, không đoán."""


@dataclass(frozen=True)
class CalendarEntry:
    """``event_at``: giờ công bố UTC; chưa chắc giờ → ``all_day`` và 0:00 giờ New York ngày đó."""
    key: str
    event: EconomicEvent
    event_at: datetime
    all_day: bool = False
    detail: dict[str, Any] = field(default_factory=dict, hash=False)


Get = Callable[[str], str]


class Fetcher:
    """GET chỉ tới các host cho phép, https, không theo chuyển hướng."""

    def __init__(self, hosts: frozenset[str], transport: httpx.BaseTransport | None = None,
                 max_time: float = MAX_TIME) -> None:
        self._hosts, self._max_time = hosts, max_time
        self._http = httpx.Client(timeout=20.0, transport=transport, follow_redirects=False,
                                  headers={"User-Agent": USER_AGENT})

    def get(self, url: str) -> str:
        u = urlsplit(url)
        if u.scheme != "https" or u.netloc not in self._hosts:
            raise SourceError("BAD_URL")
        end, body = time.monotonic() + self._max_time, bytearray()
        try:
            with self._http.stream("GET", url) as r:
                if r.status_code != 200:
                    raise SourceError(error_code_for_http(r.status_code))
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise SourceError("RESPONSE_TOO_LARGE")
                    if time.monotonic() > end:
                        raise SourceError("TIMEOUT")
        except httpx.HTTPError as e:
            raise SourceError(error_code_for_exception(e)) from None
        return body.decode("utf-8-sig", errors="replace")

    def close(self) -> None:
        self._http.close()


def keep_from(now: datetime) -> datetime:
    """Sự kiện cũ hơn mốc này không cần đọc lại."""
    return now - timedelta(days=7)
