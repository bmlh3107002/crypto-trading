"""Nhìn lại các lệnh người dùng tự đánh (MAN-06). Thiết kế: ``docs/thiet-ke/27-nhin-lai.md``.

Chỉ nói về **đã xảy ra**. Không có tỉ lệ thắng dự báo, không có điểm số cho lệnh sắp tới.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import Field

from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract

Count = Annotated[int, Field(ge=0)]


class StopSlip(Contract):
    """Một SL đã chạm: giá đặt và giá khớp thật."""
    trigger: Decimal
    price: Decimal
    #: Phần trăm của giá đặt; dương = khớp xấu hơn.
    slip: Decimal


class EntryRules(Contract):
    #: Mã các luật vướng; mã các thứ lúc đó không kiểm được.
    broken: tuple[str, ...]
    unknown: tuple[str, ...]
    #: ``False``: lệnh đóng trong phút đầu, chưa xét SL và mức lỗ.
    settled: bool
    #: Phần trăm vốn có thể mất, một phút sau khi vào.
    share: Decimal | None = None


class ReviewTrade(Contract):
    symbol: str
    side: Side
    opened_at: UtcDatetime
    #: ``None`` = đang mở.
    closed_at: UtcDatetime | None
    #: Khối lượng lớn nhất lúc giữ.
    qty: Decimal
    #: Giá trung bình của mọi lần vào, mọi lần ra.
    entry: Decimal | None
    exit: Decimal | None
    #: USDT, **gồm** phí và funding. ``fees`` âm = đã trả.
    result: Decimal
    fees: Decimal
    funding: Decimal
    #: Có phí bằng đồng chưa quy ra USDT được, chưa nằm trong ``result``.
    unpriced: bool
    stops: tuple[StopSlip, ...] = ()
    #: ``None`` = bot không thấy lúc vào lệnh, không biết có vướng luật không.
    rules: EntryRules | None = None


class RuleCount(Contract):
    code: str
    trades: Count
    #: Tổng lãi lỗ của các lệnh đó.
    result: Decimal


class SlipStats(Contract):
    count: Count
    mean: Decimal
    worst: Decimal
    #: Số lần tệ hơn mức giả định.
    over: Count


class Review(Contract):
    env: BinanceEnv
    days: Annotated[int, Field(gt=0)]
    start: UtcDatetime
    #: Lịch sử trong máy đã đủ tới lúc này; ``None`` = đang tải lần đầu.
    read_at: UtcDatetime | None
    #: Các lệnh **đóng** trong kỳ và đủ lần khớp.
    closed: Count
    wins: Count
    losses: Count
    result: Decimal
    fees: Decimal
    funding: Decimal
    #: Đủ số lệnh để bắt đầu rút ra điều gì đó; ``need`` = cần chừng này.
    enough: bool
    need: Count
    #: Tổng của sổ lãi lỗ trong kỳ, tính theo ngày sàn ghi. Khác ``result`` ở phần của lệnh đang mở,
    #: lệnh mở từ trước kỳ, và dòng không gắn được vào lệnh nào.
    booked: Decimal
    #: Trượt giá của SL; ``None`` = chưa có SL nào chạm. ``assumed`` = mức bot đang giả định.
    slips: SlipStats | None
    assumed_slip: Decimal
    #: Số lệnh bot thấy lúc vào, số lệnh trong đó có vướng ít nhất một luật, và theo từng luật.
    judged: Count
    broke: Count
    rules: tuple[RuleCount, ...]
    #: Mới → cũ, gồm cả lệnh đang mở. ``more`` = số lệnh cũ hơn không liệt kê.
    trades: tuple[ReviewTrade, ...]
    more: Count
    #: Những thứ làm thống kê còn thiếu: lệnh đóng trong kỳ mà thiếu lần khớp (không tính vào đâu
    #: cả), số lần khớp chưa lấy được, cặp có khối lượng không khớp.
    partial: Count
    missing: Count
    odd: tuple[str, ...]
