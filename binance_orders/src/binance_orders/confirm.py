"""Gửi mà không biết sàn đã nhận chưa → hỏi lại cho tới khi **chắc**.

Hai cách chắc: sàn trả về đúng lệnh đó, hoặc sàn nói không có ở một lần hỏi **bắt đầu sau** khi
lệnh hết hạn (``recvWindow``) cộng ``MARGIN_MS``. Trước hạn mà sàn nói không có thì chưa kết luận:
lệnh có thể còn đang trên đường.
"""

from __future__ import annotations

from collections.abc import Callable

from binance_gateway.errors import ClockNotSyncedError, GatewayError, IpBannedError

from binance_orders.client import RECV_WINDOW_MS
from binance_orders.errors import OutcomeUnknownError

#: Bù sai số đo giờ (tối đa nửa khứ hồi) và lúc sàn ghi lệnh chậm. Chọn tay, chưa có số đo.
MARGIN_MS = 2000
EVERY = 0.25


def confirm[T](unknown: OutcomeUnknownError, find: Callable[[], T | None], *,
               now_ms: Callable[[], int], pause: Callable[[float], object],
               give_up_ms: int = 30_000) -> T | None:
    """Trả lệnh tìm thấy; ``None`` = chắc chắn sàn không nhận. Hỏi mãi không được (mất mạng, bị cấm)
    → ném lại ``OutcomeUnknownError``: bên gọi **không** được coi là không có lệnh."""
    try:
        start = now_ms()
        expires = start + RECV_WINDOW_MS if unknown.expires_ms is None else unknown.expires_ms
        while True:
            asked = now_ms()
            try:
                got = find()
            except (IpBannedError, ClockNotSyncedError):
                raise unknown from None
            except GatewayError:
                pass
            else:
                if got is not None:
                    return got
                if asked >= expires + MARGIN_MS:
                    return None
            if now_ms() - start >= give_up_ms:
                raise unknown
            pause(EVERY)
    except ClockNotSyncedError:  # đồng hồ hỏng giữa chừng: không còn biết đã quá hạn chưa
        raise unknown from None
