"""Lãi lỗ ngày và tuần của tài khoản người dùng, lấy từ sàn (MAN-05). Không trộn với sổ giả lập
(``contracts/risk_ledger.py``)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import Field

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract

Usdt = Annotated[Decimal, Field(ge=0)]


class LossPeriod(Contract):
    """Ngày hoặc tuần đang chạy (DEC-58). Mọi số tiền là USDT."""
    start: UtcDatetime
    until: UtcDatetime
    #: Gốc để tính mức: số nhỏ hơn giữa số dư ví đầu kỳ và vốn trong hồ sơ (DEC-60).
    base: Decimal
    #: Phần trăm của ``base``: người dùng tự đặt (DEC-87).
    percent: Decimal
    limit: Usdt
    #: Đã chốt trong kỳ, **gồm** phí và funding.
    realized: Decimal
    fees: Decimal
    funding: Decimal
    #: Điểm lỗ sâu nhất của ``realized`` trong kỳ; 0 = chưa lúc nào lỗ.
    worst: Annotated[Decimal, Field(le=0)]
    #: ``worst`` đã tới mức: giữ tới hết kỳ, kể cả khi sau đó có lãi (DEC-61).
    hit: bool
    #: Đang lỗ bao nhiêu, tính cả lệnh đang treo lỗ; và mức còn lại.
    used: Usdt
    left: Usdt
    #: Nạp trừ rút trong kỳ. Không phải lãi lỗ.
    moved: Decimal


class LossBook(Contract):
    env: BinanceEnv
    #: Lúc đọc số dư và vị thế; lúc đọc lịch sử lãi lỗ.
    read_at: UtcDatetime
    history_at: UtcDatetime
    #: DEC-60: số nhỏ hơn giữa số dư ví và vốn trong hồ sơ.
    equity: Decimal
    #: ``None`` = chưa có hồ sơ rủi ro, chỉ tính theo số dư ví.
    capital: Decimal | None
    #: Tổng lỗ của các lệnh đang treo lỗ (≤ 0). Lệnh đang treo lãi không bù vào.
    floating: Annotated[Decimal, Field(le=0)]
    #: Các lệnh đang mở có thể lỗ tổng cộng bao nhiêu, theo SL đang có trên sàn (DEC-76).
    open_risk: Usdt
    day: LossPeriod
    week: LossPeriod
    #: Những thứ làm các số trên có thể còn **thiếu**. Trống hết = đủ.
    #: Số dư đổi thêm chừng này mà lịch sử của sàn chưa có dòng nào giải thích.
    unexplained: Decimal = Decimal(0)
    #: Đồng không quy ra USDT được, và loại dòng bot chưa biết.
    unpriced: tuple[str, ...] = ()
    unknown_kinds: tuple[str, ...] = ()
    #: Có lệnh không tính được rủi ro → ``open_risk`` là mức **ít nhất**.
    open_risk_partial: bool = False

    @property
    def complete(self) -> bool:
        """Lãi lỗ đã chốt là đủ. Rủi ro lệnh đang mở xét riêng."""
        return not (self.unexplained or self.unpriced or self.unknown_kinds)
