"""Tiện ích thời gian (CORE-01 kiểu ``UtcDatetime``, CORE-04 phần còn lại).

Mọi thời gian lưu trữ / API dùng UTC. Binance dùng mốc **mili-giây từ epoch Unix** (``openTime``,
``closeTime``, ``serverTime``, ``timestamp`` khi ký) → chuyển đổi hoàn toàn bằng số nguyên, không
qua float. (Soát 2026-12-15: thử 200.000 mốc thật thì cách qua float chưa lệch lần nào, nhưng float
không có bảo đảm chính xác tới mili-giây; số nguyên thì có.)

Nguồn: gold_trading@72b7dd2 ``backend/src/gold_trading/common/time.py`` (``utcnow``,
``UtcDatetime``). Thêm mới: ``Clock``, ``ensure_utc``, đổi mốc mili-giây Binance.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated

from pydantic import AfterValidator

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_ONE_MS = timedelta(milliseconds=1)

#: Nguồn thời gian tiêm được: code phụ thuộc thời gian nhận ``clock`` thay vì gọi thẳng
#: ``datetime.now`` → test cố định được thời điểm.
Clock = Callable[[], datetime]


def utcnow() -> datetime:
    """Giờ hiện tại của máy, UTC, có tz."""
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Trả về ``value`` đổi sang UTC. Datetime không có múi giờ là mơ hồ (giờ máy? giờ server
    Binance?) → ``ValueError``, không đoán."""
    if not isinstance(value, datetime):
        raise TypeError(f"cần datetime, nhận {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime phải có timezone (UTC)")
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]
"""Datetime bắt buộc có timezone, luôn chuẩn hóa về UTC."""


def from_epoch_ms(ms: int) -> datetime:
    """Mốc mili-giây của Binance → datetime UTC, chính xác tới mili-giây.

    Chỉ nhận ``int`` không âm. ``bool``, ``float``, chuỗi bị từ chối: Binance trả các mốc thời gian
    là số nguyên; nhận kiểu khác là dấu hiệu đọc nhầm trường → báo lỗi thay vì đoán.
    """
    if isinstance(ms, bool) or not isinstance(ms, int):
        raise TypeError(f"mốc mili-giây phải là int, nhận {type(ms).__name__}")
    if ms < 0:
        raise ValueError(f"mốc mili-giây âm: {ms}")
    try:
        return EPOCH + timedelta(milliseconds=ms)
    except OverflowError:
        raise ValueError(f"mốc mili-giây vượt năm 9999: {ms}") from None


def to_epoch_ms(value: datetime) -> int:
    """Datetime có tz → mốc mili-giây. Phần dưới mili-giây khác 0 → ``ValueError`` (dùng cho ranh
    giới nến / truy vấn, nơi làm tròn âm thầm sẽ lệch). Muốn làm tròn xuống thì dùng
    ``floor_epoch_ms``."""
    utc = ensure_utc(value)
    if utc.microsecond % 1000:
        raise ValueError(f"{utc.isoformat()} có phần dưới mili-giây — dùng floor_epoch_ms")
    return floor_epoch_ms(utc)


def floor_epoch_ms(value: datetime) -> int:
    """Datetime có tz → mốc mili-giây, làm tròn **xuống** (vd. ``timestamp`` khi ký request)."""
    utc = ensure_utc(value)
    if utc < EPOCH:
        raise ValueError(f"thời điểm trước epoch: {utc.isoformat()}")
    return (utc - EPOCH) // _ONE_MS
