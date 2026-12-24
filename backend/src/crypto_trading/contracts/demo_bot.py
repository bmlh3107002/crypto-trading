"""Những gì phần Tiền giả của trang "Lệnh & vị thế" hiện (EXE-06).
Mọi tiền ở đây là **tiền giả** trên sàn demo."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum, unique

from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.demo_profile import DemoProfile
from crypto_trading.contracts.pnl_day import PnlDay
from crypto_trading.contracts.risk_ledger import RiskBudget


@unique
class BotSetup(StrEnum):
    READY = "READY"
    NO_KEY = "NO_KEY"
    BAD_KEY = "BAD_KEY"  # thiếu khóa bí mật, sai dạng, hoặc hai ô giống nhau
    REAL_KEY = "REAL_KEY"  # đang là khóa của sàn thật
    NOT_TESTNET = "NOT_TESTNET"  # app đang đặt cho sàn thật


class BotTrade(Contract):
    trade_id: str
    source: str
    symbol: str
    side: Side
    qty: Decimal
    leverage: int
    sent_at: UtcDatetime
    #: SL lúc vào và SL sau các lần dời.
    first_stop: Decimal
    stop: Decimal
    exit_at: UtcDatetime | None = None
    closed_at: UtcDatetime | None = None
    entry: Decimal | None = None
    exit: Decimal | None = None
    #: Sau phí và funding; ``None`` = chưa đóng, hoặc sàn không cho biết đủ.
    result: Decimal | None = None
    fee: Decimal | None = None
    funding: Decimal | None = None
    reason: str | None = None


class OpenTrade(BotTrade):
    """Lệnh đang giữ, kèm số sàn báo ở lần đọc gần nhất (có thể chưa có)."""
    filled: bool
    #: Đã thấy SL trên sàn.
    protected: bool
    closing: str | None
    mark: Decimal | None = None
    liquidation: Decimal | None = None
    margin: Decimal | None = None
    unrealized: Decimal | None = None


class Turn(Contract):
    """Tuần này bot chạy luật nào, tới lúc nào, rồi tới luật nào (DEC-89)."""
    strategy: str
    until: UtcDatetime
    then: str


class RuleResult(Contract):
    """Mọi lệnh đã đóng của một luật, để xem máy chạy đủ các luật. **Không** để chọn luật
    (DEC-91)."""
    source: str
    closed: int
    #: Trong đó, số lệnh sàn không cho biết đủ lãi lỗ; ``result`` chưa gồm các lệnh này.
    unknown: int
    result: Decimal


class BotView(Contract):
    setup: BotSetup
    safety: SafetyState
    #: Vì sao lúc này chưa vào lệnh.
    waiting: str | None = None
    #: Phần canh lệnh chưa đọc được sàn vì gì, và lần đọc trọn vẹn gần nhất.
    problem: str | None = None
    read_at: UtcDatetime | None = None
    #: Ví USDT trên sàn demo.
    balance: Decimal | None = None
    drills: int = 0
    drills_needed: int
    trade: OpenTrade | None = None
    profile: DemoProfile | None = None
    budget: RiskBudget | None = None
    #: Lệnh đã đóng, mới → cũ.
    history: tuple[BotTrade, ...] = ()
    more: int = 0
    days: tuple[PnlDay, ...] = ()
    turn: Turn | None = None
    rules: tuple[RuleResult, ...] = ()
