"""Kiểm một lệnh người dùng **sắp tự đặt** (MAN-01). Thiết kế: ``docs/thiet-ke/23-kiem-lenh.md``.

Hàm thuần: nhận lệnh định vào và mọi thứ đã đọc, trả khối lượng tối đa và **đủ mọi** điều vướng.
Không gửi lệnh, không lưu, không nêu hướng. Không dùng cổng duyệt và sổ rủi ro của phần tự động.

Kết luận chỉ có ba loại. Thiếu bất cứ dữ liệu nào thì không bao giờ là ``CLEAR``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum, unique
from typing import Annotated

from pydantic import Field, model_validator

from crypto_trading.common.enums import EconomicEvent, Side
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Quantity, Symbol
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.risk_ledger import Cap
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk import policy
from crypto_trading.risk.budget import DAY, WEEK, day_start, round_down, week_start
from crypto_trading.risk.calculator import Typed
from crypto_trading.risk.sizing import Refusal, SizedOrder, size_order
from crypto_trading.safety.entry_gate import BlockReason, ComingBlock, EntryBlock

ZERO = Decimal(0)
#: Giá và luật thời điểm đổi liên tục: quá chừng này thì phải kiểm lại.
VALID = timedelta(minutes=1)
#: Nêu trước các lần chặn theo lịch bắt đầu trong khoảng này.
AHEAD = timedelta(hours=4)

Lost = Annotated[Decimal, Field(ge=0, le=1_000_000_000, decimal_places=8)]

#: Cổng chặn **không biết** thì là chưa kiểm được. Lý do lạ thêm sau này rơi vào phía vướng luật.
UNKNOWN = frozenset({
    BlockReason.CALENDAR_UNKNOWN, BlockReason.FED_NEWS_UNKNOWN, BlockReason.MAINTENANCE_UNKNOWN,
    BlockReason.PRICE_STALE, BlockReason.GATE_ERROR})
#: Hai lý do đầu gộp cả Testnet, nơi người dùng không đặt lệnh: ở đây xét lại bằng bộ lọc của sàn
#: thật. Nến chỉ dùng cho chiến lược, không luật nào bên dưới cần tới.
NOT_FOR_MANUAL = frozenset({
    BlockReason.PAIR_UNUSABLE, BlockReason.DELIST, BlockReason.CANDLES_BAD})
#: Không tính được, khác với vướng luật.
CANNOT_SIZE = frozenset({Refusal.FILTERS_CONFLICT, Refusal.ORDER_TOO_LARGE})


class TradeToCheck(Contract):
    symbol: Symbol
    side: Side
    entry: Typed
    stop: Typed
    #: Ba số người dùng tự khai, ``None`` = để trống = chưa biết. Lỗ là số dương; đang lãi thì là 0.
    #: Các lệnh đang mở (mọi cặp) có thể lỗ tổng cộng chừng này nếu đều chạm SL.
    open_risk: Lost | None = None
    lost_today: Lost | None = None
    #: Gồm cả hôm nay.
    lost_week: Lost | None = None


@unique
class Verdict(StrEnum):
    BLOCKED = "BLOCKED"
    INCOMPLETE = "INCOMPLETE"
    CLEAR = "CLEAR"


class Finding(Contract):
    """Một điều đang vướng hoặc chưa kiểm được. ``code``: mã của ``BlockReason``, ``Refusal``,
    ``CAP_<mức>``, hoặc mã riêng của phần này."""
    code: str
    event: EconomicEvent | None = None
    until: UtcDatetime | None = None
    #: Mức tối đa, phần còn được lỗ (chỉ ``CAP_*``), và số USDT cần để hết vướng.
    limit: Decimal | None = None
    left: Decimal | None = None
    need: Decimal | None = None


class Coming(Contract):
    """Lần chặn theo lịch sắp bắt đầu. Chỉ để biết trước, không tính là vướng luật."""
    code: str
    event: EconomicEvent
    start: UtcDatetime
    end: UtcDatetime


class TradeCheck(Contract):
    at: UtcDatetime
    expires_at: UtcDatetime
    verdict: Verdict
    #: Vốn trong hồ sơ, số tiền lệnh này được lỗ và mức quyết định nó. ``None`` = chưa có hồ sơ.
    capital: Decimal | None
    room: Quantity | None
    limited_by: Cap | None
    #: Khối lượng và đòn bẩy **tối đa**. ``None`` = không tính được hoặc không có lệnh nào vừa.
    order: SizedOrder | None
    #: Phần phí, trượt giá, funding dự phòng nằm trong ``order.loss_at_stop``. SL quá gần thì gần
    #: như cả khoản lỗ là phần này.
    costs_at_stop: Quantity | None
    blocked: tuple[Finding, ...]
    unchecked: tuple[Finding, ...]
    coming: tuple[Coming, ...]

    @model_validator(mode="after")
    def _honest(self) -> TradeCheck:
        want = Verdict.BLOCKED if self.blocked else Verdict.INCOMPLETE if self.unchecked \
            else Verdict.CLEAR
        if self.verdict is not want or (want is Verdict.CLEAR and self.order is None):
            raise ValueError("kết luận không khớp với các điều đã nêu")
        return self


@dataclass(frozen=True)
class Room:
    cap: Cap
    limit: Decimal
    #: Phần người dùng khai đã dùng của mức này. 0 = mức này không phải nguyên nhân.
    used: Decimal
    left: Decimal
    until: datetime | None = None


@dataclass(frozen=True)
class CheckFacts:
    profile: RiskSettings | None
    #: Bộ lọc của sàn **thật** và nó có đang được đọc đều không.
    rules: SymbolRules | None
    rules_fresh: bool
    table: MarginTable
    #: Mark price còn mới; ``None`` = đứng hoặc mất.
    mark: Decimal | None
    blocks: Sequence[EntryBlock]
    #: ``None`` = không đọc được lịch.
    coming: Sequence[ComingBlock] | None


def rooms(p: RiskSettings, t: TradeToCheck, now: datetime) -> tuple[Decimal, list[Room]]:
    """Vốn hiện tại và bốn mức, theo đúng cách ``risk.budget`` tính cho phần tự động.

    Không biết người dùng nhập vốn lúc đầu tuần, sáng nay hay vừa xong. Mọi mức đều tăng theo vốn
    đầu tuần, nên lấy vốn đầu tuần **nhỏ nhất** trong ba trường hợp là ra lệnh nhỏ nhất.
    """
    held, today = t.open_risk or ZERO, t.lost_today or ZERO
    week = today if t.lost_week is None else t.lost_week
    week_base = p.paper_capital - max(ZERO, today - week)
    equity = week_base - week
    day_base = equity + today

    def room(cap: Cap, base: Decimal, percent: Decimal, used: Decimal, gone: Decimal,
             until: datetime | None = None) -> Room:
        limit = max(ZERO, base * percent / 100)
        return Room(cap, limit, used, max(ZERO, round_down(limit - gone)), until)

    return equity, [
        room(Cap.PER_TRADE, equity, p.risk_percent, ZERO, ZERO),
        room(Cap.OPEN, equity, policy.MAX_OPEN_RISK_PERCENT, held, held),
        room(Cap.DAY, day_base, policy.DAILY_LOSS_PERCENT, today, today + held,
             day_start(now) + DAY),
        room(Cap.WEEK, week_base, policy.WEEKLY_LOSS_PERCENT, t.lost_week or ZERO, week + held,
             week_start(now) + WEEK)]


def _price(t: TradeToCheck, f: CheckFacts) -> tuple[list[Finding], list[Finding]]:
    """So với giá đang chạy: bắt lỗi gõ nhầm số, và SL đã bị giá vượt qua."""
    s, blocked, unchecked = t.side.sign, [], []
    if f.mark is None:
        return [], [Finding(code=BlockReason.PRICE_STALE.value)]
    if f.rules is not None:
        # PERCENT_PRICE: sàn không nhận lệnh mua cao hơn, lệnh bán thấp hơn mark price quá mức này.
        low, high = f.mark * f.rules.percent_down, f.mark * f.rules.percent_up
        if t.entry > high if t.side is Side.LONG else t.entry < low:
            blocked.append(Finding(code="ENTRY_REJECTED"))
        elif not low <= t.entry <= high:
            unchecked.append(Finding(code="ENTRY_FAR"))
    if s * (t.entry - t.stop) > 0 and s * (f.mark - t.stop) <= 0:
        blocked.append(Finding(code="STOP_PASSED"))
    return blocked, unchecked


def _size(t: TradeToCheck, f: CheckFacts, equity: Decimal, caps: Sequence[Room]) \
        -> tuple[SizedOrder | None, list[Finding], list[Finding]]:
    p, need, order = f.profile, None, None
    blocked, unchecked = [], []
    if t.side.sign * (t.entry - t.stop) <= 0:
        blocked.append(Finding(code=Refusal.STOP_WRONG_SIDE.value))
    elif f.rules is not None:
        # Chưa có hồ sơ thì ngân sách 0: vẫn kiểm được giá và SL, không ra con số nào.
        got = size_order(
            side=t.side, entry=t.entry, stop=t.stop, available=equity,
            risk_budget=min((c.left for c in caps), default=ZERO),
            max_leverage=p.max_leverage if p is not None else 1, costs=policy.COSTS,
            rules=f.rules, table=f.table)
        if isinstance(got, SizedOrder):
            order = got
        elif got.reason is Refusal.BUDGET_TOO_SMALL:
            need = got.need
        else:
            (unchecked if got.reason in CANNOT_SIZE else blocked).append(
                Finding(code=got.reason.value, need=got.need))
    full = [c for c in caps if (c.cap is Cap.PER_TRADE or c.used > 0)
            and (c.left <= 0 or (need is not None and c.left < need))]
    blocked += [Finding(code=f"CAP_{c.cap.value}", limit=c.limit, left=c.left, need=need,
                        until=c.until) for c in full]
    if need is not None and caps and not full:
        # Đủ tiền mà vẫn không ra lệnh nào: các bộ lọc của sàn mâu thuẫn nhau.
        unchecked.append(Finding(code=Refusal.FILTERS_CONFLICT.value))
    return order, blocked, unchecked


def check(t: TradeToCheck, f: CheckFacts, *, now: datetime) -> TradeCheck:
    if t.symbol != f.table.symbol or (f.rules is not None and f.rules.symbol != t.symbol):
        raise ValueError("lệnh, bộ lọc, bậc ký quỹ không cùng một cặp")
    p = f.profile
    equity, caps = rooms(p, t, now) if p is not None else (ZERO, [])
    order, blocked, unchecked = _size(t, f, equity, caps)

    price_blocked, price_unchecked = _price(t, f)
    # Giá gõ nhầm làm mọi con số khác vô nghĩa: nêu đầu tiên.
    blocked, unchecked = price_blocked + blocked, price_unchecked + unchecked
    if f.rules is not None and f.rules.delist_at is not None:
        blocked.append(Finding(code=BlockReason.DELIST.value))
    for b in f.blocks:
        if b.symbol in (None, t.symbol) and b.reason not in NOT_FOR_MANUAL:
            (unchecked if b.reason in UNKNOWN else blocked).append(
                Finding(code=b.reason.value, event=b.event, until=b.until))
    if f.coming is None:
        unchecked.append(Finding(code=BlockReason.GATE_ERROR.value))
    unchecked += [Finding(code=code) for code, missing in (
        ("NO_RULES", f.rules is None), ("RULES_OLD", f.rules is not None and not f.rules_fresh),
        ("NO_PROFILE", p is None), ("NO_OPEN_RISK", t.open_risk is None),
        ("NO_LOST_TODAY", t.lost_today is None), ("NO_LOST_WEEK", t.lost_week is None)) if missing]

    unchecked = list(dict.fromkeys(unchecked))  # cổng chặn và phần này cùng thấy giá đứng
    tight = min(caps, key=lambda c: c.left, default=None)
    return TradeCheck(
        at=now, expires_at=now + VALID, order=order,
        costs_at_stop=order.loss_at_stop - order.qty * abs(t.entry - t.stop) if order else None,
        verdict=Verdict.BLOCKED if blocked else Verdict.INCOMPLETE if unchecked else Verdict.CLEAR,
        capital=p.paper_capital if p is not None else None,
        room=tight.left if tight else None, limited_by=tight.cap if tight else None,
        blocked=tuple(blocked), unchecked=tuple(unchecked),
        coming=tuple(Coming(code=c.reason.value, event=c.event, start=c.start, end=c.end)
                     for c in f.coming or ()))
