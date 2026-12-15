"""Ký request SIGNED của Binance (HMAC SHA256).

Theo tài liệu chính thức (developers.binance.com, USDⓈ-M Futures — General Info, "SIGNED Endpoint
Examples ... HMAC Keys", đọc 2026-12-15): chữ ký = HMAC SHA256 của **đúng chuỗi query đã gửi**
(khóa = secretKey), gửi bằng tham số ``signature`` đặt **cuối cùng**; khóa API gửi ở header
``X-MBX-APIKEY``. Test so với ví dụ trong tài liệu.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Sequence
from urllib.parse import urlencode

#: Cửa sổ chấp nhận timestamp (ms). Tài liệu: mặc định 5000 nếu không gửi. Gửi tường minh.
DEFAULT_RECV_WINDOW_MS = 5000


def sign(payload: str, secret: str) -> str:
    """Chữ ký hex (chữ thường) của ``payload``."""
    if not secret:
        raise ValueError("thiếu secret")
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def signed_query(
    params: Sequence[tuple[str, str | int]],
    *,
    timestamp_ms: int,
    secret: str,
    recv_window_ms: int = DEFAULT_RECV_WINDOW_MS,
) -> str:
    """Chuỗi query đầy đủ: ``params`` (giữ nguyên thứ tự) + ``recvWindow`` + ``timestamp`` +
    ``signature`` (cuối cùng). Ký đúng chuỗi sẽ gửi → không lệch do mã hóa lại."""
    names = [k for k, _ in params]
    for reserved in ("signature", "timestamp", "recvWindow"):
        if reserved in names:
            raise ValueError(f"tham số {reserved} do hàm này tự thêm")
    if isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int) or timestamp_ms <= 0:
        raise ValueError("timestamp_ms phải là int dương")
    if not 0 < recv_window_ms <= 60_000:
        raise ValueError("recvWindow phải trong (0, 60000] ms")
    body = urlencode([*params, ("recvWindow", recv_window_ms), ("timestamp", timestamp_ms)])
    return f"{body}&signature={sign(body, secret)}"
