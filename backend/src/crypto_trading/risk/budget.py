"""Lệnh tới còn được lỗ bao nhiêu (LED-01, LED-02). Hàm thuần: nhận các dòng sổ, trả các mức.

Bốn mức, lấy mức nhỏ nhất: mỗi lệnh (hồ sơ, DEC-05), tổng các lệnh đang mở (DEC-36), phần lỗ còn lại
của ngày và của tuần (DEC-05). Gần chạm mức ngày / tuần thì lệnh **nhỏ đi** chứ không vượt (DEC-59).

Các mức tính trên vốn hiện tại = vốn đã nhập + lãi lỗ đã chốt (DEC-60). Lệnh đang mở được tính như
thể đã thua, nên mọi SL cùng khớp thì lỗ của ngày vẫn trong mức, trừ khi giá trượt quá dự phòng.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Protocol

from crypto_trading.contracts.risk_ledger import (
    Cap,
    LedgerEvent,
    LedgerKind,
    LossLock,
    Period,
    RiskBudget,
)

ZERO = Decimal(0)
#: Bước tiền nhỏ nhất sổ ghi được.
STEP = Decimal("0.00000001")
DAY, WEEK = timedelta(days=1), timedelta(days=7)


class Profile(Protocol):
    """Năm số của tiền thật (DEC-87) hoặc của bot tiền giả (DEC-81)."""
    @property
    def paper_capital(self) -> Decimal: ...
    @property
    def risk_percent(self) -> Decimal: ...
    @property
    def open_risk_percent(self) -> Decimal: ...
    @property
    def daily_loss_percent(self) -> Decimal: ...
    @property
    def weekly_loss_percent(self) -> Decimal: ...
    @property
    def at(self) -> datetime: ...


def round_down(x: Decimal) -> Decimal:
    """Về phía âm: mức được phép không lớn lên, lãi lỗ không đẹp lên."""
    return x.quantize(STEP, ROUND_FLOOR)


def round_up(x: Decimal) -> Decimal:
    return x.quantize(STEP, ROUND_CEILING)


def day_start(at: datetime) -> datetime:
    return datetime.combine(at.date(), time(), at.tzinfo)


def week_start(at: datetime) -> datetime:
    return day_start(at) - timedelta(days=at.weekday())


def held(events: Sequence[LedgerEvent]) -> dict[str, LedgerEvent]:
    """Các lệnh còn giữ chỗ. Không tự hết hạn: vị thế có thể vẫn đang ở trên sàn (DEC-61)."""
    ended = {e.trade_id for e in events if e.kind in (LedgerKind.RELEASE, LedgerKind.CLOSE)}
    return {e.trade_id: e for e in events
            if e.kind is LedgerKind.RESERVE and e.trade_id not in ended}


def _pnl(events: Sequence[LedgerEvent]) -> Decimal:
    return sum((e.pnl for e in events if e.pnl is not None), ZERO)


def least_since(profiles: Sequence[Profile], first: datetime | None,
                of: Callable[[Profile], Decimal]) -> Decimal:
    """Số trong hồ sơ dùng cho một kỳ có lệnh đầu tiên lúc ``first``. Kỳ đã có lệnh thì **nâng số
    không nới mức** của kỳ đó (không thì lỗ chạm mức rồi vẫn gỡ được bằng cách gõ lại); hạ thì siết
    ngay."""
    if first is None:
        return of(profiles[-1])
    # Cùng lúc thì coi như hồ sơ lưu **sau**: phía chặt hơn.
    after = [i for i, p in enumerate(profiles) if p.at >= first]
    known = max(after[0] - 1, 0) if after else len(profiles) - 1
    return min(of(p) for p in profiles[known:])


def capital_since(profiles: Sequence[Profile], first: datetime | None) -> Decimal:
    return least_since(profiles, first, lambda p: p.paper_capital)


def _period(profiles: Sequence[Profile], events: Sequence[LedgerEvent], start: datetime,
            length: timedelta, percent_of: Callable[[Profile], Decimal],
            at_risk: Decimal) -> Period:
    inside = [e for e in events if e.at >= start]
    before = events[:len(events) - len(inside)]
    first = inside[0].at if inside else None
    base, percent = capital_since(profiles, first) + _pnl(before), \
        least_since(profiles, first, percent_of)
    limit, pnl = max(ZERO, base * percent / 100), _pnl(inside)
    return Period(start=start, until=start + length, base=base, limit=limit, pnl=pnl,
                  left=max(ZERO, limit + pnl - at_risk))


def lock_at(events: Sequence[LedgerEvent], now: datetime) -> LossLock | None:
    """Đã chạm mức thì khóa **hết kỳ**, kể cả khi lệnh khác đóng lãi sau đó. Tuần luôn hết sau ngày
    nên xét tuần trước."""
    week = [e for e in events if e.week_stop and e.at >= week_start(now)]
    day = [e for e in events if e.day_stop and e.at >= day_start(now)]
    if not (got := week or day):
        return None
    return LossLock(by=Cap.WEEK if week else Cap.DAY,
                    until=week_start(now) + WEEK if week else day_start(now) + DAY,
                    no_room=all(e.kind is LedgerKind.STOP for e in got))


def budget(profiles: Sequence[Profile], events: Sequence[LedgerEvent],
           now: datetime) -> RiskBudget | None:
    """``profiles`` theo phiên bản tăng dần, ``events`` theo thứ tự ghi. ``None``: chưa có hồ sơ."""
    if not profiles:
        return None
    if events:
        # Đồng hồ máy lùi: không quay về kỳ trước, nơi các khoản lỗ vừa ghi chưa xảy ra.
        now = max(now, events[-1].at)
    profile, realized = profiles[-1], _pnl(events)
    equity = profile.paper_capital + realized
    at_risk = sum((e.risk for e in held(events).values()), ZERO)
    per_trade = max(ZERO, equity * profile.risk_percent / 100)
    open_left = max(ZERO, equity * profile.open_risk_percent / 100 - at_risk)
    day = _period(profiles, events, day_start(now), DAY,
                  lambda p: p.daily_loss_percent, at_risk)
    week = _period(profiles, events, week_start(now), WEEK,
                   lambda p: p.weekly_loss_percent, at_risk)
    lock = lock_at(events, now)
    room, cap = min(((per_trade, Cap.PER_TRADE), (open_left, Cap.OPEN), (day.left, Cap.DAY),
                     (week.left, Cap.WEEK)), key=lambda x: x[0])
    return RiskBudget(
        at=now, capital=profile.paper_capital, realized=realized, equity=equity,
        per_trade=per_trade, held=at_risk, open_left=open_left, day=day, week=week, lock=lock,
        allowed=ZERO if lock else round_down(room), limited_by=lock.by if lock else cap)


def no_room(p: Period, need: Decimal) -> bool:
    """DEC-63: kỳ này đã lỗ, và phần còn lại không đủ cho lệnh nhỏ nhất có thể lỗ ``need``."""
    return p.pnl < 0 and need > p.left


def period_too_small(b: RiskBudget, need: Decimal) -> bool:
    """Lệnh nhỏ nhất không vừa **chỉ vì** lỗ của ngày / tuần. Vốn quá nhỏ hay còn lệnh đang mở thì
    không phải: chờ sang ngày mới cũng không vừa hơn."""
    return need <= min(b.per_trade, b.open_left) and (no_room(b.day, need) or no_room(b.week, need))


def hits(p: Period) -> bool:
    """Lỗ **đã chốt** trong kỳ tới mức tối đa. Lệnh đang mở chưa tính ở đây."""
    return p.pnl < 0 and p.limit + p.pnl <= 0
