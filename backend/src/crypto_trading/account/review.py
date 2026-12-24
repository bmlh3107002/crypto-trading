"""Ghép lịch sử trong DB thành thống kê lệnh tự đánh (MAN-06). Chỉ đọc DB, không gọi sàn."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from crypto_trading.account.entries import SETTLE, SETTLED
from crypto_trading.account.feed import AccountFeed, AccountStatus
from crypto_trading.account.fills import FillState
from crypto_trading.account.income import DAY_LAG, KEEP
from crypto_trading.account.ledger import FEE, FUNDING, TRADING, USDT
from crypto_trading.account.parse import Fill, Income, StopHit
from crypto_trading.account.trades import Trade, group, share_out, stop_fills
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, UtcDatetime
from crypto_trading.contracts.account_review import (
    EntryRules,
    Review,
    ReviewTrade,
    RuleCount,
    SlipStats,
    StopSlip,
)
from crypto_trading.contracts.base import Contract
from crypto_trading.contracts.pnl_day import PnlDay
from crypto_trading.risk import policy
from crypto_trading.risk.budget import DAY, WEEK, day_start, week_start
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.account_trades import Entry, Gap, TradeStore

ZERO = Decimal(0)
#: Ít hơn chừng này lệnh thì chưa nói được gì ngoài các con số.
ENOUGH = 30
#: Số lệnh liệt kê.
SHOWN = 200
PERIODS = (7, 30, 90)
#: Bot thấy lệnh sau lúc khớp tối đa chừng này; và đồng hồ hai bên lệch nhau chừng này.
SEEN_AFTER, SKEW = timedelta(seconds=90), timedelta(seconds=5)
#: Lịch sử trong máy cũ hơn chừng này thì không nói là "đã đủ".
FRESH = timedelta(minutes=15)


@dataclass(frozen=True)
class History:
    rows: Sequence[Income]
    fills: Sequence[Fill]
    stops: Sequence[StopHit]
    entries: Sequence[Entry]
    prices: Mapping[str, Decimal]


class ReviewView(Contract):
    status: AccountStatus
    env: BinanceEnv | None = None
    review: Review | None = None


class CalendarView(Contract):
    """Lãi lỗ theo ngày của tài khoản người dùng, cho bảng lịch."""
    status: AccountStatus
    env: BinanceEnv | None = None
    #: Lịch sử trong máy bắt đầu từ ngày này; trước đó là **không biết**, không phải là 0.
    since: date | None = None
    #: Lần đọc lịch sử gần nhất; ``None`` = đang thiếu hoặc đã cũ.
    read_at: UtcDatetime | None = None
    days: tuple[PnlDay, ...] = ()


def by_day(h: History, gaps: Sequence[Gap] = ()) -> tuple[PnlDay, ...]:
    """Tiền theo sổ của sàn (lãi lỗ, phí, funding, ghi vào ngày phát sinh); nạp rút không tính.
    Số lệnh đếm từ các lần khớp, nên ngày còn thiếu lần khớp thì tiền vẫn đủ mà số lệnh chưa rõ."""
    unsure = {g.at.date() for g in gaps}
    rows: dict[date, list[Income]] = {}
    for r in h.rows:
        if r.kind in TRADING:
            rows.setdefault(r.at.date(), []).append(r)
    closed = Counter(t.closed_at.date() for t in trades_of(h) if t.closed_at is not None)
    return tuple(PnlDay(
        day=d, result=_value(rows.get(d, ()), h.prices, TRADING),
        closed=None if d in unsure else closed[d],
        partial=d not in rows or any(r.asset != USDT and r.asset not in h.prices for r in rows[d]))
        for d in sorted({*rows, *closed}))


def trades_of(h: History) -> list[Trade]:
    """Mọi lệnh, lãi lỗ đã chia xong."""
    g = group(h.fills)
    share_out(g, h.rows, h.prices)
    return list(g.trades)


def _value(rows: Sequence[Income], prices: Mapping[str, Decimal], kinds: frozenset[str]) -> Decimal:
    return sum((r.amount * (Decimal(1) if r.asset == USDT else prices.get(r.asset, ZERO))
                for r in rows if r.kind in kinds), ZERO)


def _rules(trades: Sequence[Trade], entries: Sequence[Entry]) -> dict[int, EntryRules]:
    """Bản ghi lúc vào thuộc lệnh **mở gần nhất** trước lúc bot thấy."""
    out: dict[int, EntryRules] = {}
    for e in entries:
        mine = [t for t in trades if (t.symbol, t.side) == (e.symbol, e.side)
                and t.opened_at - SKEW <= e.seen_at <= t.opened_at + SEEN_AFTER]
        if not mine:
            continue
        t = max(mine, key=lambda t: t.opened_at)
        broken, unknown = e.detail["broken"], e.detail["unknown"]
        settled, share = e.detail["settled"], e.detail["share"]
        if t.closed_at is not None and t.closed_at < e.seen_at + SETTLE:
            # Đóng rồi mở lại trong phút đầu: phần xét ở phút thứ nhất là của lệnh sau.
            broken, unknown = ([c for c in x if c not in SETTLED] for x in (broken, unknown))
            settled, share = False, None
        out[id(t)] = EntryRules(broken=tuple(broken), unknown=tuple(unknown), settled=settled,
                                share=Decimal(share) if share is not None else None)
    return out


def review(h: History, *, env: BinanceEnv, days: int, now: datetime, read_at: datetime | None,
           odd: tuple[str, ...] = (), gaps: Sequence[Gap] = ()) -> Review:
    """``days`` ngày gần nhất, tính cả hôm nay; ngày bắt đầu lúc 00:00 UTC (DEC-58)."""
    start = day_start(now) - (days - 1) * DAY
    every = trades_of(h)
    rules = _rules(every, h.entries)
    hits = {(s.symbol, s.order_id): s for s in h.stops}
    done = [t for t in every if t.closed_at is not None and t.closed_at >= start]
    closed = [t for t in done if t.whole]
    slips = {id(t): stop_fills(t, hits) for t in every if t.whole}
    all_slips = [x.slip for t in closed for x in slips[id(t)]]
    assumed = policy.COSTS.stop_slippage * 100
    judged = [(t, r) for t in closed if (r := rules.get(id(t))) is not None]
    codes = dict.fromkeys(c for _, r in judged for c in r.broken)
    counts = [RuleCount(code=c, trades=len(mine), result=sum((t.result for t in mine), ZERO))
              for c in codes for mine in ([t for t, r in judged if c in r.broken],)]
    # Cặp đang thiếu lần khớp thì "đang mở" có thể là lệnh đã đóng từ lâu.
    unsure = {*odd, *(g.symbol for g in gaps)}
    opened = [t for t in every if t.whole and t.closed_at is None and t.symbol not in unsure]
    listed = sorted(closed + opened,
                    key=lambda t: (t.closed_at is None, t.closed_at or t.opened_at, t.opened_at),
                    reverse=True)
    inside = [r for r in h.rows if r.at >= start]
    return Review(
        env=env, days=days, start=start, read_at=read_at, closed=len(closed),
        wins=sum(t.result > 0 for t in closed), losses=sum(t.result < 0 for t in closed),
        result=sum((t.result for t in closed), ZERO), fees=sum((t.fees for t in closed), ZERO),
        funding=sum((t.funding for t in closed), ZERO), enough=len(closed) >= ENOUGH, need=ENOUGH,
        booked=_value(inside, h.prices, TRADING),
        slips=SlipStats(count=len(all_slips), mean=sum(all_slips, ZERO) / len(all_slips),
                        worst=max(all_slips), over=sum(x > assumed for x in all_slips))
        if all_slips else None,
        assumed_slip=assumed, judged=len(judged), broke=sum(bool(r.broken) for _, r in judged),
        rules=tuple(sorted(counts, key=lambda c: (-c.trades, c.code))),
        trades=tuple(ReviewTrade(
            symbol=t.symbol, side=t.side, opened_at=t.opened_at, closed_at=t.closed_at, qty=t.qty,
            entry=t.entry, exit=t.exit, result=t.result, fees=t.fees, funding=t.funding,
            unpriced=t.unpriced, rules=rules.get(id(t)),
            stops=tuple(StopSlip(trigger=x.trigger, price=x.price, slip=x.slip)
                        for x in slips[id(t)])) for t in listed[:SHOWN]),
        more=max(0, len(listed) - SHOWN), partial=len(done) - len(closed),
        missing=len(gaps), odd=odd)


@dataclass(frozen=True)
class DayResult:
    """Một quãng đã qua, để nói trong tin buổi sáng. Tiền theo sổ lãi lỗ, đủ mọi dòng."""
    result: Decimal
    fees: Decimal
    funding: Decimal
    #: Số lệnh đóng trong quãng.
    closed: int
    #: Có dòng nào không (kể cả chỉ có phí hay funding).
    any: bool
    #: Có khoản tính bằng đồng chưa quy ra USDT được, nên các số trên còn thiếu.
    unpriced: bool = False


class Reviews:
    def __init__(self, feed: AccountFeed, income: IncomeStore, trades: TradeStore, *,
                 clock: Clock) -> None:
        self._feed, self._income, self._trades, self._clock = feed, income, trades, clock
        self._account = feed.account

    def _history(self, now: datetime) -> tuple[History, FillState | None]:
        env, state = self._feed.env, self._feed.fills
        since = day_start(now - KEEP)
        return History(self._income.rows(env, self._account, since),
                       self._trades.fills(env, self._account),
                       self._trades.stops(env, self._account), self._trades.entries(env),
                       state.prices if state is not None else {}), state

    def _read_at(self, now: datetime) -> datetime | None:
        at = self._feed.saved_at
        return at if at is not None and timedelta(0) <= now - at <= FRESH else None

    def view(self, days: int) -> ReviewView:
        now, account = self._clock(), self._feed.view()
        env = self._feed.env
        if account.status is AccountStatus.KEY_UNSAFE:
            return ReviewView(status=account.status, env=env)
        h, state = self._history(now)
        return ReviewView(status=AccountStatus.OK, env=env, review=review(
            h, env=env, days=days, now=now, read_at=self._read_at(now),
            odd=state.odd if state is not None else (),
            gaps=self._trades.gaps(env, self._account, day_start(now - KEEP))))

    def calendar(self) -> CalendarView:
        now, account, env = self._clock(), self._feed.view(), self._feed.env
        if account.status is AccountStatus.KEY_UNSAFE:
            return CalendarView(status=account.status, env=env)
        since = day_start(now - KEEP)
        h, _ = self._history(now)
        gaps = self._trades.gaps(env, self._account, since)
        return CalendarView(status=AccountStatus.OK, env=env, since=since.date(),
                            read_at=self._read_at(now),
                            days=tuple(d for d in by_day(h, gaps) if d.day >= since.date()))

    def ready(self, now: datetime) -> bool:
        """Lịch sử trong máy đã đủ cho mọi thứ trước 00:00 UTC hôm nay."""
        at, state = self._read_at(now), self._feed.fills
        return at is not None and at >= day_start(now) + DAY_LAG \
            and state is not None and state.at >= at and not state.busy

    def before(self, now: datetime) -> tuple[DayResult, DayResult | None]:
        """Ngày vừa hết; thêm tuần vừa hết nếu hôm nay là thứ Hai."""
        h, _ = self._history(now)
        every, today = trades_of(h), day_start(now)

        def result(start: datetime) -> DayResult:
            rows = [r for r in h.rows if start <= r.at < today and r.kind in TRADING]
            return DayResult(
                _value(rows, h.prices, TRADING), _value(rows, h.prices, frozenset({FEE})),
                _value(rows, h.prices, frozenset({FUNDING})),
                sum(t.closed_at is not None and start <= t.closed_at < today for t in every),
                bool(rows), any(r.asset != USDT and r.asset not in h.prices for r in rows))
        return result(today - DAY), result(today - WEEK) if week_start(now) == today else None
