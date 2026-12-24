"""Đề xuất lệnh của chiến lược (STR-02). Thiết kế: ``docs/thiet-ke/12-chien-luoc-v1.md``.

Đề xuất **chưa phải lệnh**: chưa qua cổng chặn, nhận định, khối lượng và sổ rủi ro (RSK-04). Không
mang khối lượng hay đòn bẩy, và không có trường nào nói về khả năng thắng.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from enum import StrEnum, unique
from typing import Any

from pydantic import model_validator

from crypto_trading.common.enums import Side, SourceStatus, Timeframe
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Price, Symbol


@unique
class EntryProblem(StrEnum):
    """Vì sao **lúc này** không được vào theo đề xuất."""
    NOT_YET_KNOWN = "NOT_YET_KNOWN"
    EXPIRED = "EXPIRED"
    BACK_INSIDE = "BACK_INSIDE"  # giá đã quay vào trong đỉnh / đáy vừa phá
    TOO_FAR = "TOO_FAR"  # giá đã chạy quá xa giá đóng nến


def proposal_id(strategy: str, symbol: str, bar_close: datetime) -> str:
    """Một chiến lược, một cặp, một nến → một mã, dù tính lại bao nhiêu lần hay nến bị sàn sửa."""
    raw = f"{strategy}|{symbol}|{bar_close.isoformat()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


class TradeProposal(Contract):
    proposal_id: str
    strategy: str
    symbol: Symbol
    side: Side
    bar_close: UtcDatetime
    created_at: UtcDatetime
    #: Từ lúc này trở đi không được vào lệnh theo đề xuất này nữa.
    expires_at: UtcDatetime
    #: Giá đóng của nến tín hiệu.
    close: Price
    #: Giá quay lại tới đây thì đề xuất hết đúng: đỉnh (mua) / đáy (bán) vừa bị phá; với luật đảo
    #: chiều thì không có mức nào vừa phá nên là chính SL.
    level: Price
    atr: Price
    #: Chưa làm tròn theo bước giá; làm tròn lúc tính khối lượng, theo bộ lọc của sàn nhận lệnh.
    stop: Price
    #: Giá vào được phép cách ``close`` tối đa chừng này.
    max_drift: Price

    @model_validator(mode="after")
    def _check(self) -> TradeProposal:
        s = self.side.sign
        if not s * self.stop < s * (self.close - s * self.max_drift):
            raise ValueError("SL sai chiều, hoặc nằm trong khoảng giá được vào")
        if not s * self.close > s * self.level:
            raise ValueError("giá đóng chưa vượt đỉnh / đáy")
        if not self.bar_close <= self.created_at < self.expires_at:
            raise ValueError("đề xuất phải tạo sau khi nến đóng và trước khi hết hạn")
        if self.proposal_id != proposal_id(self.strategy, self.symbol, self.bar_close):
            raise ValueError("proposal_id không khớp nội dung")
        return self

    def entry_problem(self, price: Decimal, now: datetime) -> EntryProblem | None:
        """``None`` = giá và giờ vẫn cho phép vào. Các cổng khác là việc của bước duyệt."""
        if now < self.created_at:
            return EntryProblem.NOT_YET_KNOWN
        if now >= self.expires_at:
            return EntryProblem.EXPIRED
        if not self.side.sign * price > self.side.sign * self.level:
            return EntryProblem.BACK_INSIDE
        return EntryProblem.TOO_FAR if abs(price - self.close) > self.max_drift else None


class StrategyResult(Contract):
    """Kết quả xét một nến của một cặp, kể cả khi không có tín hiệu. Lưu ở ``job_log.result``."""
    strategy: str
    symbol: Symbol
    timeframe: Timeframe
    as_of: UtcDatetime
    computed_at: UtcDatetime
    expires_at: UtcDatetime
    status: SourceStatus
    #: Vì sao không xét được; rỗng khi xét được.
    reasons: tuple[str, ...] = ()
    quality_flags: tuple[str, ...] = ()
    close: Price | None = None
    atr: Price | None = None
    #: Hai mức luật so với giá đóng: đỉnh / đáy các nến **trước** nến đang xét (``breakout-1``), dải
    #: Bollinger (``reversal-1``), khung đầu ngày (``range-1``).
    channel_high: Price | None = None
    channel_low: Price | None = None
    signal: Side | None = None
    #: Có tín hiệu mà không có đề xuất = bot biết nến này khi đã quá hạn vào lệnh.
    proposal: TradeProposal | None = None
    input: dict[str, Any] = {}

    @model_validator(mode="after")
    def _check(self) -> StrategyResult:
        if not self.as_of <= self.computed_at:
            raise ValueError("as_of sau lúc tính (nhìn trước tương lai)")
        if self.expires_at <= self.as_of:
            raise ValueError("expires_at phải sau as_of")
        usable = self.status is SourceStatus.HEALTHY
        numbers = (self.close, self.atr, self.channel_high, self.channel_low)
        if usable == bool(self.reasons) or {usable} != {x is not None for x in numbers}:
            raise ValueError("chỉ dữ liệu HEALTHY mới có số; không HEALTHY thì phải có lý do")
        if self.signal is not None and not usable:
            raise ValueError("dữ liệu hỏng thì không có tín hiệu")
        p = self.proposal
        if p is not None and (p.strategy, p.symbol, p.side, p.bar_close, p.created_at) != (
                self.strategy, self.symbol, self.signal, self.as_of, self.computed_at):
            raise ValueError("đề xuất không khớp kết quả")
        return self

    def status_at(self, now: datetime) -> SourceStatus:
        """Kết quả tốt nhưng ngoài hạn là ``STALE``."""
        fresh = self.computed_at <= now < self.expires_at
        return SourceStatus.STALE if self.status is SourceStatus.HEALTHY and not fresh \
            else self.status
