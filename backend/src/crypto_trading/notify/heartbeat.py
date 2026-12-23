"""Báo "vẫn còn sống" cho dịch vụ bên ngoài (NTF-09, DEC-57).

Máy mất điện, tắt, ngủ hoặc mất mạng thì không chương trình nào trên máy báo được. Phần canh app gọi
một địa chỉ riêng của healthchecks.io mỗi 5 phút; ngừng gọi thì **họ** nhắn người dùng.

- Tùy chọn: chưa điền ``CT_HEARTBEAT_URL`` thì không gọi ra ngoài.
- Địa chỉ là bí mật (ai có nó thì giả được "còn sống"): giữ trong ``Secret``, không vào log.
- Chỉ gọi đúng một máy chủ, không gửi kèm nội dung nào. Họ thấy địa chỉ IP và giờ gọi.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Mapping

import httpx

from crypto_trading.common.secrets import Secret, error_code_for_exception, error_code_for_http
from crypto_trading.ops.logging import register_secret

log = logging.getLogger("crypto_trading.watchdog")

URL_VAR = "CT_HEARTBEAT_URL"
_URL = re.compile(r"https://hc-ping\.com/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})")
EVERY, RETRY = 300.0, 60.0
TIMEOUT = httpx.Timeout(5.0)
MAX_TIME, MAX_BYTES = 10.0, 1024


class BadUrl(ValueError):
    """Đã điền nhưng không đúng dạng. Không nhắc lại giá trị."""


def load_heartbeat(env: Mapping[str, str]) -> Secret | None:
    raw = (env.get(URL_VAR) or "").strip()
    if not raw:
        return None
    if len(raw) >= 8:
        register_secret(raw)
    found = _URL.fullmatch(raw)
    if found is None:
        raise BadUrl(URL_VAR)
    register_secret(found.group(1))
    return Secret("heartbeat_url", raw)


def ping(url: Secret, *, timeout: httpx.Timeout = TIMEOUT,
         max_time: float = MAX_TIME) -> str | None:
    """``None`` = họ đã ghi nhận; ngược lại là mã lỗi ngắn. Không ném lỗi mạng."""
    end, raw = time.monotonic() + max_time, bytearray()
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as http, \
                http.stream("GET", url.reveal()) as r:
            if r.status_code != 200:
                return error_code_for_http(r.status_code)
            for chunk in r.iter_bytes():
                raw += chunk
                if len(raw) > MAX_BYTES or time.monotonic() > end:
                    return "BAD_RESPONSE"
    except (httpx.HTTPError, OSError) as e:
        return error_code_for_exception(e)
    # Họ trả 200 cả khi địa chỉ không còn: phải đọc chữ.
    said = bytes(raw).strip()
    return None if said == b"OK" else "NOT_FOUND" if b"not found" in said else \
        "RATE_LIMITED" if b"rate limited" in said else "BAD_RESPONSE"


class Heartbeat:
    def __init__(self, url: Secret, *, send: Callable[[Secret], str | None] = ping,
                 mono: Callable[[], float] = time.monotonic) -> None:
        self._url, self._send, self._mono = url, send, mono
        self._next = 0.0
        self._last: str | None = "NOT_YET"

    def beat(self) -> None:
        """Gọi mỗi nhịp; tự biết đã tới lúc chưa."""
        if self._mono() < self._next:
            return
        got = self._send(self._url)
        self._next = self._mono() + (EVERY if got is None else RETRY)
        if got != self._last:
            if got is None:
                log.info("dịch vụ bên ngoài đã ghi nhận")
            else:
                log.error("không báo được cho dịch vụ bên ngoài", extra={"error_code": got})
        self._last = got
