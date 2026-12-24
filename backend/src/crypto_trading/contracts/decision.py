"""Quyết định của cổng duyệt cho một đề xuất lệnh (RSK-04). Thiết kế:
``docs/thiet-ke/18-cong-duyet-lenh.md``.

Mang theo **nguyên** mọi thứ đã dùng để quyết: đề xuất, nhận định, giá, bộ lọc sàn, mức còn được lỗ,
nên sau này tính lại được mà không phải đọc bảng khác.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field, model_validator

from crypto_trading.common.enums import SafetyState, TradingMode
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Price
from crypto_trading.contracts.market_view import MarketView
from crypto_trading.contracts.risk_ledger import RiskBudget
from crypto_trading.contracts.strategy import TradeProposal
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk.sizing import SizedOrder


@unique
class Outcome(StrEnum):
    APPROVED = "APPROVED"
    REFUSED = "REFUSED"


@unique
class Veto(StrEnum):
    """Vì sao **lúc này** không duyệt. Vài mã kèm chi tiết sau dấu hai chấm: ``BLOCKED:DELIST``."""
    STRATEGY_NOT_PASSED = "STRATEGY_NOT_PASSED"
    #: Chưa có phần nào nhận lệnh đã duyệt (GĐ8): duyệt thì chỗ trong sổ rủi ro bị giữ mãi.
    NO_EXECUTOR = "NO_EXECUTOR"
    #: Sổ rủi ro chỉ ghi vốn giả lập.
    MODE_NOT_PAPER = "MODE_NOT_PAPER"
    SAFETY = "SAFETY"  # + trạng thái
    LOSS_LOCK = "LOSS_LOCK"
    #: Bot tiền giả chưa chạy đủ lệnh tập (DEC-80).
    DRILLING = "DRILLING"
    #: Bot tiền giả: tuần của nến tín hiệu là lượt của luật khác (DEC-89).
    NOT_TURN = "NOT_TURN"
    #: Đồng hồ máy lệch với Binance, hoặc chưa đo được.
    CLOCK_BAD = "CLOCK_BAD"
    BLOCKED = "BLOCKED"  # + lý do của cổng chặn
    NO_VIEW = "NO_VIEW"
    #: Sàn sửa nến, tính lại thì không còn tín hiệu đó.
    SIGNAL_CHANGED = "SIGNAL_CHANGED"
    OTHER_PAIR = "OTHER_PAIR"  # DEC-42
    OTHER_PAIR_UNKNOWN = "OTHER_PAIR_UNKNOWN"
    #: DEC-42: có lệnh mở vào lúc tín hiệu ra, hoặc từ đó tới giờ.
    TRADE_OPEN = "TRADE_OPEN"
    NO_PRICE = "NO_PRICE"
    PRICE = "PRICE"  # + EntryProblem
    NO_RULES = "NO_RULES"
    NO_MARGIN_TABLE = "NO_MARGIN_TABLE"
    NO_PROFILE = "NO_PROFILE"
    SIZE = "SIZE"  # + Refusal
    #: DEC-63: phần còn được lỗ của ngày / tuần không đủ cho lệnh nhỏ nhất.
    NO_ROOM = "NO_ROOM"
    #: Xét quá lâu, số đọc đầu tiên đã cũ.
    TOO_SLOW = "TOO_SLOW"


class Decision(Contract):
    decision_id: str
    policy_version: str
    mode: TradingMode
    outcome: Outcome
    #: Mọi lý do cùng lúc; rỗng khi duyệt.
    reasons: tuple[str, ...]
    at: UtcDatetime
    proposal: TradeProposal
    safety: SafetyState
    view: MarketView
    #: Giá sẽ khớp nếu vào lúc này: giá bán của sàn khi mua, giá mua khi bán.
    price: Price | None
    rules: SymbolRules | None
    budget: RiskBudget | None
    profile_version: Annotated[int, Field(ge=1)] | None
    #: Trần đòn bẩy của hồ sơ lúc đó.
    max_leverage: Annotated[int, Field(ge=1)] | None
    #: Có thể có cả khi từ chối vì lý do khác: cỡ lệnh **nếu** được vào.
    order: SizedOrder | None
    #: Số USDT tối thiểu để hết lý do ``SIZE`` / ``NO_ROOM``.
    need: Decimal | None = None

    @model_validator(mode="after")
    def _check(self) -> Decision:
        p, o, b = self.proposal, self.order, self.budget
        if (self.outcome is Outcome.APPROVED) == bool(self.reasons):
            raise ValueError("từ chối thì phải có lý do, duyệt thì không")
        if o is not None and (o.symbol, o.side, o.entry) != (p.symbol, p.side, self.price):
            raise ValueError("cỡ lệnh không khớp đề xuất")
        if self.view.symbol != p.symbol:
            raise ValueError("nhận định của cặp khác")
        if self.outcome is Outcome.REFUSED:
            return self
        if o is None or b is None or b.lock or not o.loss_at_stop <= b.allowed:
            raise ValueError("duyệt thì phải có cỡ lệnh nằm trong mức được lỗ")
        if self.safety is not SafetyState.ACTIVE or self.mode is not TradingMode.PAPER:
            raise ValueError("chỉ duyệt khi bot đang hoạt động ở chế độ giả lập")
        if p.entry_problem(o.entry, self.at) or not self.view.usable_at(self.at):
            raise ValueError("duyệt thì đề xuất và nhận định phải còn hạn")
        return self


class DecisionNote(Contract):
    """Phần Dashboard cần của quyết định mới nhất cho một đề xuất."""
    outcome: Outcome
    reasons: tuple[str, ...]
    at: UtcDatetime
    need: Decimal | None


def note(d: Decision) -> DecisionNote:
    return DecisionNote(outcome=d.outcome, reasons=d.reasons, at=d.at, need=d.need)


def veto(code: Veto, detail: StrEnum | str | None = None) -> str:
    return code.value if detail is None else f"{code.value}:{getattr(detail, 'value', detail)}"

