"""Ba kết cục **không thành công** của một lần gửi, tách hẳn nhau vì cách xử lý khác nhau:

- ``OrderRejectedError``: sàn đã trả lời là không nhận. Chắc chắn không có lệnh.
- ``NotSentError``: chưa nối được tới sàn. Chắc chắn không có lệnh.
- ``OutcomeUnknownError``: **không biết** sàn đã nhận chưa. Phải hỏi lại sàn theo mã lệnh
  (``confirm``), không bao giờ gửi lại mù.

Các lỗi còn lại của gateway (429, 418, lệch giờ, đường dẫn cấm) cũng chắc chắn là không có lệnh.

Như gateway: lỗi chỉ mang mã ngắn, không mang URL, chữ ký, khóa hay câu báo lỗi gốc.
"""

from __future__ import annotations

from binance_gateway.errors import BINANCE_CODES, GatewayError

#: Mã của phần đặt lệnh (trang Error Codes, đọc 2026-12-24). -4130 không có trong trang đó. -4130 và
#: -4509 đặt tên theo lần thử thật trên sàn demo cùng ngày (thiết kế 28).
ORDER_CODES: dict[int, str] = BINANCE_CODES | {
    -1008: "OVERLOADED",
    -1111: "BAD_PRECISION",
    -2010: "NEW_ORDER_REJECTED",
    -2011: "CANCEL_REJECTED",  # "Unknown order sent": không còn lệnh đó để hủy
    -2013: "NO_SUCH_ORDER",
    -2018: "BALANCE_NOT_SUFFICIENT",
    -2019: "MARGIN_NOT_SUFFICIENT",
    -2021: "WOULD_TRIGGER_NOW",
    -2022: "REDUCE_ONLY_REJECTED",
    -2027: "MAX_LEVERAGE_RATIO",
    -4046: "MARGIN_TYPE_UNCHANGED",
    -4047: "OPEN_ORDERS_EXIST",
    -4048: "POSITION_EXISTS",
    -4116: "DUPLICATED_ID",
    -4130: "CLOSE_STOP_EXISTS",  # đã có một SL đóng-hết đang chờ
    -4131: "MARKET_PRICE_TOO_FAR",
    -4142: "WOULD_TRIGGER_NOW",
    -4164: "MIN_NOTIONAL",
    -4509: "NO_POSITION",  # đặt SL đóng-hết khi chưa có vị thế
}
#: Sàn trả mã lỗi nhưng lệnh **vẫn có thể đã được nhận**. -1006, -1007 ghi rõ "execution status
#: unknown"; -1000, -1001 là lỗi nội bộ, tài liệu không nói lệnh ra sao nên coi là không biết.
UNKNOWN_CODES = frozenset({-1000, -1001, -1006, -1007})


class OrderRejectedError(GatewayError):
    """Sàn không nhận. ``code`` là mã ngắn, ``binance_code`` là số của sàn."""


class NotSentError(GatewayError):
    """Chưa nối được tới sàn nên chưa gửi gì."""


class OutcomeUnknownError(GatewayError):
    """Không biết sàn đã nhận chưa. Sau ``expires_ms`` (giờ server) sàn không nhận lệnh này nữa;
    ``None`` = sàn báo đã nhận nhưng câu trả lời không đọc được, hoặc là của lệnh khác."""

    def __init__(self, code: str, *, expires_ms: int | None, http_status: int | None = None,
                 binance_code: int | None = None) -> None:
        super().__init__(code, http_status=http_status, binance_code=binance_code)
        self.expires_ms = expires_ms
