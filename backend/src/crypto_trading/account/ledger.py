"""Lãi lỗ ngày và tuần từ lịch sử số dư của sàn (MAN-05). Hàm thuần. Thiết kế:
``docs/thiet-ke/26-so-lai-lo.md``.

Mỗi lần số dư ví đổi, sàn ghi một dòng. Vì vậy ``số dư − tổng các dòng`` luôn ra **một** số không
đổi (số dư lúc đầu quãng). Số đó đổi nghĩa là đang thiếu dòng: nói ra, không đoán.

Nạp, rút, chuyển ví không phải lãi lỗ. Loại dòng lạ cũng không tính là lãi lỗ, nhưng được nêu tên và
làm sổ thành "chưa đủ".
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby

from crypto_trading.account.parse import Income
from crypto_trading.contracts.account import AccountSnapshot
from crypto_trading.contracts.account_ledger import LossBook, LossPeriod
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.risk import policy
from crypto_trading.risk.budget import (
    DAY,
    WEEK,
    capital_since,
    day_start,
    least_since,
    round_down,
    round_up,
    week_start,
)
from crypto_trading.risk.open_risk import open_risk

ZERO = Decimal(0)
USDT = "USDT"
FEE, FUNDING = "COMMISSION", "FUNDING_FEE"
#: Lệch nhỏ hơn chừng này không phải là thiếu dòng.
DUST = Decimal("0.0001")
#: Lãi lỗ do giao dịch. Tên loại: tài liệu và thư viện chính thức của Binance, đọc 2026-12-24.
TRADING = frozenset({
    "REALIZED_PNL", FEE, FUNDING, "SPECIAL_FUNDING_FEE", "INSURANCE_CLEAR",
    "DELIVERED_SETTELMENT", "POSITION_LIMIT_INCREASE_FEE", "OPTIONS_PREMIUM_FEE",
    "OPTIONS_SETTLE_PROFIT"})
#: Tiền vào ra không do lệnh. Thưởng và hoàn phí nằm ở đây để không bù vào khoản lỗ.
MOVES = frozenset({
    "TRANSFER", "INTERNAL_TRANSFER", "CROSS_COLLATERAL_TRANSFER", "STRATEGY_UMFUTURES_TRANSFER",
    "COIN_SWAP_DEPOSIT", "COIN_SWAP_WITHDRAW", "AUTO_EXCHANGE", "WELCOME_BONUS",
    "CONTEST_REWARD", "BFUSD_REWARD", "REFERRAL_KICKBACK", "COMMISSION_REBATE", "API_REBATE",
    "FEE_RETURN"})


@dataclass(frozen=True)
class Facts:
    """Lịch sử đã đọc trọn từ ``start``, theo thứ tự thời gian."""
    start: datetime
    rows: tuple[Income, ...]
    #: ``số dư USDT − tổng các dòng USDT``, đã thấy đứng yên.
    opening: Decimal
    #: Giá USDT của các đồng khác có trong lịch sử.
    prices: Mapping[str, Decimal]
    read_at: datetime


def opening(wallet: Decimal, rows: Iterable[Income]) -> Decimal:
    return wallet - sum((r.amount for r in rows if r.asset == USDT), ZERO)


def lowest(steps: Iterable[tuple[datetime, Decimal]]) -> Decimal:
    """Điểm thấp nhất của tổng cộng dồn, không quá 0. Các dòng cùng một giây là một việc (sàn ghi
    lãi và phí của một lần đóng thành nhiều dòng), nên cộng xong cả giây mới xét."""
    total = low = ZERO
    for _, group in groupby(steps, key=lambda s: s[0]):
        total += sum((x for _, x in group), ZERO)
        low = min(low, total)
    return low


def _period(facts: Facts, wallet: Decimal, profiles: Sequence[RiskProfile], floating: Decimal,
            value: Callable[[Income], Decimal], start: datetime, length: timedelta,
            percent_of: Callable[[RiskProfile], Decimal], default: Decimal) -> LossPeriod:
    inside = [r for r in facts.rows if r.at >= start]
    trades = [(r.at, value(r)) for r in inside if r.kind in TRADING]
    moves = [(r.at, r.amount) for r in inside if r.kind not in TRADING and r.asset == USDT]
    first = trades[0][0] if trades else None
    # DEC-60: tiền nạp trước lệnh đầu tiên của kỳ là vốn. Sau đó nạp thêm không nới mức, rút thì
    # siết. Cùng lúc với lệnh đầu thì coi như vào sau: phía chặt hơn.
    early = [m for m in moves if first is None or m[0] < first]
    base = opening(wallet, inside) + sum((x for _, x in early), ZERO) \
        + lowest(moves[len(early):])
    percent = default
    if profiles:
        # Đã có lệnh trong kỳ thì nâng mức chỉ có tác dụng từ kỳ sau, hạ thì siết ngay.
        base = min(base, capital_since(profiles, first))
        percent = least_since(profiles, first, percent_of)
    base = round_down(base)
    limit = max(ZERO, round_down(base * percent / 100))
    realized, worst = sum((x for _, x in trades), ZERO), lowest(trades)
    hit = worst < 0 and worst + limit <= 0
    used = max(ZERO, -(realized + floating))
    return LossPeriod(
        start=start, until=start + length, base=base, percent=percent, limit=limit,
        realized=realized,
        fees=sum((value(r) for r in inside if r.kind == FEE), ZERO),
        funding=sum((value(r) for r in inside if r.kind == FUNDING), ZERO),
        worst=worst, hit=hit, used=used, left=ZERO if hit else max(ZERO, limit - used),
        moved=sum((x for _, x in moves), ZERO))


def loss_book(facts: Facts, a: AccountSnapshot, profiles: Sequence[RiskProfile],
              now: datetime) -> LossBook:
    """``profiles`` theo phiên bản tăng dần. ``now`` không được trước ``facts.start``."""
    if week_start(now) < facts.start:
        raise ValueError("lịch sử không đủ dài cho tuần này")
    unpriced: set[str] = set()

    def usdt(asset: str, amount: Decimal) -> Decimal:
        if asset == USDT:
            return amount
        if (price := facts.prices.get(asset)) is None:
            unpriced.add(asset)
            return ZERO
        return amount * price

    gap = opening(a.wallet, facts.rows) - facts.opening
    if abs(gap) <= DUST:
        gap = ZERO
    # Tiền vào chưa có dòng giải thích thì chưa coi là vốn; tiền mất thì tính ngay.
    wallet = a.wallet - max(gap, ZERO)
    floating = -round_up(-sum((usdt(p.margin_asset, min(p.unrealized, ZERO))
                               for p in a.positions), ZERO))
    risk = open_risk(a, policy.COSTS)
    since = week_start(now)

    def period(start: datetime, length: timedelta, percent_of: Callable[[RiskProfile], Decimal],
               default: Decimal) -> LossPeriod:
        return _period(facts, wallet, profiles, floating, lambda r: usdt(r.asset, r.amount), start,
                       length, percent_of, default)
    day = period(day_start(now), DAY, lambda p: p.daily_loss_percent, policy.DAILY_LOSS_PERCENT)
    week = period(since, WEEK, lambda p: p.weekly_loss_percent, policy.WEEKLY_LOSS_PERCENT)
    capital = profiles[-1].paper_capital if profiles else None
    return LossBook(
        env=a.env, read_at=a.read_at, history_at=facts.read_at, capital=capital,
        equity=wallet if capital is None else min(wallet, capital), floating=floating,
        open_risk=risk.total, open_risk_partial=risk.partial, day=day, week=week,
        unexplained=gap, unpriced=tuple(sorted(unpriced)),
        unknown_kinds=tuple(sorted({r.kind for r in facts.rows
                                    if r.at >= since and r.kind not in TRADING | MOVES})))
