"""Lỗi của gateway. Chỉ mang **mã ngắn** — không bao giờ mang URL (có chữ ký), header (có khóa)
hay thông điệp gốc của thư viện HTTP."""

from __future__ import annotations

# Mã lỗi Binance (trang Error Codes, USDⓈ-M Futures, đọc 2026-12-15).
BINANCE_CODES: dict[int, str] = {
    -1021: "TIMESTAMP_OUT_OF_WINDOW",  # "Timestamp for this request is outside of the recvWindow."
    -1022: "INVALID_SIGNATURE",  # "Signature for this request is not valid."
    -2008: "KEY_REJECTED",  # "Invalid Api-Key ID."
    -2014: "KEY_REJECTED",  # "API-key format invalid." (gọi thật 2026-12-23)
    -2015: "KEY_REJECTED",  # "Invalid API-key, IP, or permissions for action."
}


class GatewayError(RuntimeError):
    def __init__(self, code: str, *, http_status: int | None = None,
                 binance_code: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.binance_code = binance_code


class RateLimitedError(GatewayError):
    """429 đã nhận, hoặc đang trong thời gian lùi lại / gần ngưỡng weight → không gửi."""


class IpBannedError(GatewayError):
    """418: IP bị Binance cấm. Gateway **dừng hẳn** (mọi request sau bị từ chối tới khi khởi
    động lại); bên dùng phải HALT Safety và cảnh báo."""


class ClockNotSyncedError(GatewayError):
    """Chưa đo được / lệch giờ với server vượt ngưỡng → không ký request."""


class ForbiddenEndpointError(GatewayError):
    """Endpoint không nằm trong danh sách chỉ-đọc của GĐ0."""
