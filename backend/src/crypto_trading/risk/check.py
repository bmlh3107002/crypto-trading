"""Tính và kiểm một lệnh người dùng **sắp tự đặt** (MAN-01). Thiết kế:
``docs/thiet-ke/23-kiem-lenh.md``.

Hàm thuần: nhận lệnh định vào và mọi thứ đã đọc, trả khối lượng và **đủ mọi** điều vướng. Không gửi
lệnh, không lưu, không nêu hướng. Không dùng cổng duyệt và sổ rủi ro của phần tự động.

Khối lượng chỉ theo **vốn và mức lỗ mỗi lệnh** người dùng đặt. Mức lỗ ngày, tuần và tổng các lệnh
đang mở không thu nhỏ lệnh nữa mà chỉ cảnh báo (DEC-87). Thiếu bất cứ dữ liệu nào thì không bao giờ
là ``CLEAR``; lệnh có thể làm vượt mức nào thì cũng không.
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
from crypto_trading.contracts.account_ledger import LossBook, LossPeriod
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.candle import Quantity, Symbol
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.risk_ledger import Cap
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk import policy
from crypto_trading.risk.budget import DAY, WEEK, day_start, round_down, week_start
from crypto_trading.risk.sizing import Refusal, SizedOrder, size_order
from crypto_trading.safety.entry_gate import BlockReason, ComingBlock, EntryBlock

ZERO = Decimal(0)
#: Giá và luật thời điểm đổi liên tục: quá chừng này thì phải kiểm lại.
VALID = timedelta(minutes=1)
#: Nêu trước các lần chặn theo lịch bắt đầu trong khoảng này.
AHEAD = timedelta(hours=4)

Typed = Annotated[Decimal, Field(gt=0, le=1_000_000_000, decimal_places=8)]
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
    #: Đọc được tài khoản thật (MAN-05) thì lấy số lớn hơn giữa số khai và số của sàn.
    #: Các lệnh đang mở (mọi cặp) có thể lỗ tổng cộng chừng này nếu đều chạm SL.
    open_risk: Lost | None = None
    lost_today: Lost | None = None
    #: Gồm cả hôm nay.
    lost_week: Lost | None = None


@unique
class Verdict(StrEnum):
    BLOCKED = "BLOCKED"
    INCOMPLETE = "INCOMPLETE"
    WARNED = "WARNED"  # tính được, nhưng thua lệnh này là vượt một mức người dùng tự đặt
    CLEAR = "CLEAR"


class Finding(Contract):
    """Một điều đang vướng hoặc chưa kiểm được. ``code``: mã của ``BlockReason``, ``Refusal``,
    ``CAP_<mức>``, hoặc mã riêng của phần này."""
    code: str
    event: EconomicEvent | None = None
    until: UtcDatetime | None = None
    #: Mức tối đa và phần còn được lỗ (chỉ ``CAP_*``). ``need``: ở ``blocked`` là số USDT cần để hết
    #: vướng; ở ``warned`` là số lệnh này lỗ khi chạm SL.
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
    #: Các số lãi lỗ và lệnh đang mở lấy từ tài khoản lúc này; ``None`` = dùng số người dùng khai.
    account_at: UtcDatetime | None = None
    #: Vốn còn lại để tính (vốn người dùng nhập trừ phần đã lỗ, hoặc số dư ví nếu ít hơn), số tiền
    #: lệnh này được lỗ, và đòn bẩy tối đa người dùng đặt. ``None`` = chưa có năm số.
    capital: Decimal | None
    room: Quantity | None
    max_leverage: int | None
    #: ``None`` = không tính được. Đòn bẩy có thể thấp hơn ``max_leverage`` khi SL xa (DEC-35).
    order: SizedOrder | None
    #: Phần phí, trượt giá, funding dự phòng nằm trong ``order.loss_at_stop``. SL quá gần thì gần
    #: như cả khoản lỗ là phần này.
    costs_at_stop: Quantity | None
    blocked: tuple[Finding, ...]
    unchecked: tuple[Finding, ...]
    warned: tuple[Finding, ...]
    coming: tuple[Coming, ...]

    @model_validator(mode="after")
    def _honest(self) -> TradeCheck:
        want = _verdict(self.blocked, self.unchecked, self.warned)
        if self.verdict is not want or (want is Verdict.CLEAR and self.order is None):
            raise ValueError("kết luận không khớp với các điều đã nêu")
        return self


def _verdict(blocked: Sequence[Finding], unchecked: Sequence[Finding],
             warned: Sequence[Finding]) -> Verdict:
    return Verdict.BLOCKED if blocked else Verdict.INCOMPLETE if unchecked \
        else Verdict.WARNED if warned else Verdict.CLEAR


@dataclass(frozen=True)
class Room:
    cap: Cap
    limit: Decimal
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
    #: Sổ lãi lỗ của tài khoản **thật**; ``None`` = chưa cài khóa hoặc chưa đọc được.
    book: LossBook | None = None


def rooms(p: RiskSettings, t: TradeToCheck, now: datetime) -> tuple[Decimal, list[Room]]:
    """Vốn hiện tại và bốn mức, mức mỗi lệnh đứng đầu.

    Không biết người dùng nhập vốn lúc đầu tuần, sáng nay hay vừa xong. Mọi mức đều tăng theo vốn
    đầu tuần, nên lấy vốn đầu tuần **nhỏ nhất** trong ba trường hợp là ra lệnh nhỏ nhất.
    """
    held, today = t.open_risk or ZERO, t.lost_today or ZERO
    week = today if t.lost_week is None else t.lost_week
    week_base = p.paper_capital - max(ZERO, today - week)
    equity = week_base - week
    day_base = equity + today

    def room(cap: Cap, base: Decimal, percent: Decimal, gone: Decimal,
             until: datetime | None = None) -> Room:
        limit = max(ZERO, base * percent / 100)
        return Room(cap, limit, max(ZERO, round_down(limit - gone)), until)

    return equity, [
        room(Cap.PER_TRADE, equity, p.risk_percent, ZERO),
        room(Cap.OPEN, equity, p.open_risk_percent, held),
        room(Cap.DAY, day_base, p.daily_loss_percent, today + held, day_start(now) + DAY),
        room(Cap.WEEK, week_base, p.weekly_loss_percent, week + held, week_start(now) + WEEK)]


def book_rooms(p: RiskSettings | None, t: TradeToCheck, b: LossBook) -> tuple[Decimal, list[Room]]:
    """Như ``rooms`` nhưng vốn và lãi lỗ là số của sàn, không phải suy ra. Người dùng khai lỗ nhiều
    hơn (vd. còn đánh ở chỗ khác) thì theo số khai. Kỳ đã chạm mức thì hết chỗ tới hết kỳ (DEC-61).
    """
    held = max(t.open_risk or ZERO, b.open_risk)

    def period(cap: Cap, x: LossPeriod, typed: Decimal | None) -> Room:
        lost = max(typed or ZERO, -x.realized)
        return Room(cap, x.limit, ZERO if x.hit else max(ZERO, round_down(x.limit - lost - held)),
                    x.until)
    out = [period(Cap.DAY, b.day, t.lost_today), period(Cap.WEEK, b.week, t.lost_week)]
    equity = max(b.equity, ZERO)
    if p is None:
        return equity, out
    each, total = (equity * x / 100 for x in (p.risk_percent, p.open_risk_percent))
    return equity, [Room(Cap.PER_TRADE, each, round_down(each)),
                    Room(Cap.OPEN, total, max(ZERO, round_down(total - held))), *out]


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


def _size(t: TradeToCheck, f: CheckFacts, equity: Decimal, each: Room | None) \
        -> tuple[SizedOrder | None, list[Finding], list[Finding]]:
    p, need, order = f.profile, None, None
    blocked, unchecked = [], []
    if t.side.sign * (t.entry - t.stop) <= 0:
        blocked.append(Finding(code=Refusal.STOP_WRONG_SIDE.value))
    elif f.rules is not None:
        # Chưa có hồ sơ thì ngân sách 0: vẫn kiểm được giá và SL, không ra con số nào.
        got = size_order(
            side=t.side, entry=t.entry, stop=t.stop, available=equity,
            risk_budget=each.left if each is not None else ZERO,
            max_leverage=p.max_leverage if p is not None else 1, costs=policy.COSTS,
            rules=f.rules, table=f.table)
        if isinstance(got, SizedOrder):
            order = got
        elif got.reason is Refusal.BUDGET_TOO_SMALL:
            need = got.need
        else:
            (unchecked if got.reason in CANNOT_SIZE else blocked).append(
                Finding(code=got.reason.value, need=got.need))
    if each is not None and (each.left <= 0 or (need is not None and each.left < need)):
        blocked.append(Finding(code=f"CAP_{each.cap.value}", limit=each.limit, left=each.left,
                               need=need))
    elif each is not None and need is not None:
        # Đủ tiền mà vẫn không ra lệnh nào: các bộ lọc của sàn mâu thuẫn nhau.
        unchecked.append(Finding(code=Refusal.FILTERS_CONFLICT.value))
    return order, blocked, unchecked


def _over(caps: Sequence[Room], loss: Decimal | None) -> list[Finding]:
    """Mức ngày, tuần, tổng các lệnh đang mở: đã hết, hoặc thua lệnh này là vượt."""
    return [Finding(code=f"CAP_{c.cap.value}", limit=c.limit, left=c.left, need=loss,
                    until=c.until) for c in caps
            if c.left <= 0 or (loss is not None and loss > c.left)]


def check(t: TradeToCheck, f: CheckFacts, *, now: datetime) -> TradeCheck:
    if t.symbol != f.table.symbol or (f.rules is not None and f.rules.symbol != t.symbol):
        raise ValueError("lệnh, bộ lọc, bậc ký quỹ không cùng một cặp")
    p, book = f.profile, f.book
    equity, caps = book_rooms(p, t, book) if book is not None else rooms(p, t, now) \
        if p is not None else (ZERO, [])
    each = next((c for c in caps if c.cap is Cap.PER_TRADE), None)
    order, blocked, unchecked = _size(t, f, equity, each)
    warned = _over([c for c in caps if c is not each], order.loss_at_stop if order else None)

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
        ("NO_PROFILE", p is None),
        ("NO_OPEN_RISK", t.open_risk is None and (book is None or book.open_risk_partial)),
        ("NO_LOST_TODAY", t.lost_today is None and book is None),
        ("NO_LOST_WEEK", t.lost_week is None and book is None),
        ("LEDGER_INCOMPLETE", book is not None and not book.complete)) if missing]

    unchecked = list(dict.fromkeys(unchecked))  # cổng chặn và phần này cùng thấy giá đứng
    return TradeCheck(
        at=now, expires_at=now + VALID, order=order,
        costs_at_stop=order.loss_at_stop - order.qty * abs(t.entry - t.stop) if order else None,
        verdict=_verdict(blocked, unchecked, warned),
        account_at=book.read_at if book is not None else None,
        capital=None if p is None else round_down(equity),
        room=each.left if each else None, max_leverage=p.max_leverage if p else None,
        blocked=tuple(blocked), unchecked=tuple(unchecked), warned=tuple(warned),
        coming=tuple(Coming(code=c.reason.value, event=c.event, start=c.start, end=c.end)
                     for c in f.coming or ()))
