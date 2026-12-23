"""Theo xu hướng trên 20 đồng lớn (BTE-10, DEC-68, DEC-69).

Luật: ``docs/thiet-ke/22-xu-huong-20-dong.md``. Hàm thuần: không đọc file, không gọi sàn. Ngày là số
ngày từ 1970, theo UTC. Cỡ vị thế và lãi là phần của **vốn**. Tín hiệu và độ dao động chỉ dùng nến
đã đóng của ngày hôm trước; khớp ở giá mở của ngày.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil, isfinite, sqrt
from random import Random
from statistics import fmean, median, stdev
from typing import Any, NamedTuple

from crypto_trading.backtest import delist
from crypto_trading.backtest.data import MISSING, QUIET, TRADED
from crypto_trading.backtest.delist import drawdown, lower_bound, t_quantile

WINDOWS = (5, 10, 20, 30, 60, 90, 150, 250, 360)
FEE = 0.0005
VOL_TARGET, MAX_SIZE, VOL_DAYS, YEAR = 0.25, 2.0, 90, sqrt(365)
MAX_STOP = 0.60
BAND = 0.20
AGE, VOLUME_DAYS, MIN_VOLUME = 365, 30, 2_000_000
FUNDING_GAP = 8  # giờ


def day_of(d: date) -> int:
    return (d - date(1970, 1, 1)).days


def date_of(day: int) -> date:
    return date(1970, 1, 1) + timedelta(days=day)


START, RECENT, END = (day_of(date(y, m, 1)) for y, m in ((2021, 4), (2025, 4), (2026, 12)))
MIN_MONTHS, MAX_DROPPED, MIN_YEARLY = 68, 0.01, 0.05
MAX_DAY_LOSS, MAX_WEEK_LOSS, MAX_DRAWDOWN = 0.05, 0.10, 0.20
SHIFTS, MIN_SHIFT, MAX_SHIFT, SEED = 1000, 180, 1800, 22


@dataclass(frozen=True)
class Rule:
    coins: int = 20
    cap: float = 0.02
    stop: float = 4.0  # lần dao động một ngày
    slip: float = 0.001
    stop_slip: float = 0.005
    use_stop: bool = True
    long_only: bool = False
    hold: bool = False  # mua giữ: coi như chín khung luôn là mua
    windows: tuple[int, ...] = WINDOWS


BASE = Rule()
DOUBLED = Rule(slip=0.002, stop_slip=0.01)
HOLD = Rule(hold=True)
VARIANTS = {"chi_mua": Rule(long_only=True), "tran_5": Rule(cap=0.05),
            "khong_sl": Rule(use_stop=False), "10_dong": Rule(coins=10),
            **{f"khung_{n}": Rule(windows=(n,)) for n in WINDOWS}}


@dataclass(frozen=True)
class Daily:
    """Nến ngày liền nhau từ ngày ``start``. ``state`` như ``backtest.data``."""
    symbol: str
    start: int
    open: Sequence[float]
    high: Sequence[float]
    low: Sequence[float]
    close: Sequence[float]
    quote: Sequence[float]
    state: Sequence[int]

    def traded(self, day: int) -> bool:
        i = day - self.start
        return 0 <= i < len(self.state) and self.state[i] == TRADED


# --- tín hiệu ------------------------------------------------------------------------------------


def positions(closes: Sequence[float], n: int) -> list[int]:
    """Một khung ``n`` ngày: +1 mua, −1 bán, 0 đứng ngoài, sau khi mỗi nến đóng."""
    out, pos, stop = [], 0, 0.0
    for i, c in enumerate(closes):
        if i + 1 < n:
            out.append(0)
            continue
        window = closes[i + 1 - n:i + 1]
        up, down = max(window), min(window)
        mid, before = (up + down) / 2, pos
        if up > down and c == up:
            pos = 1
        elif up > down and c == down:
            pos = -1
        elif (pos > 0 and c <= stop) or (pos < 0 and c >= stop):
            pos = 0
        if pos != before:
            stop = mid
        elif pos > 0:
            stop = max(stop, mid)
        elif pos < 0:
            stop = min(stop, mid)
        out.append(pos)
    return out


@dataclass(frozen=True)
class Track:
    """Tín hiệu và độ dao động ngày của một đồng, chỉ ở những ngày đã đủ một năm tuổi."""
    bars: Daily
    where: Mapping[int, int]  # ngày → chỗ trong hai dãy dưới
    signals: Sequence[tuple[int, ...]]
    sigma: Sequence[float]


def streaks(b: Daily) -> list[tuple[int, int]]:
    """Các đoạn ``[đầu, cuối)`` giao dịch liền ngày. Mất nến hoặc ngày không có giao dịch thì cắt:
    tên hợp đồng được dùng lại sau khi đóng là một đồng mới."""
    out, a = [], None
    for i, s in enumerate([*b.state, MISSING]):
        if s == TRADED and a is None:
            a = i
        elif s != TRADED and a is not None:
            out.append((a, i))
            a = None
    return out


def track(b: Daily) -> Track:
    where: dict[int, int] = {}
    signals: list[tuple[int, ...]] = []
    sigma: list[float] = []
    for a, z in streaks(b):
        if z - a < AGE:
            continue
        closes = b.close[a:z]
        rows = list(zip(*(positions(closes, n) for n in WINDOWS), strict=True))
        moves = [y / x - 1 for x, y in zip(closes, closes[1:], strict=False)]
        for i in range(AGE - 1, z - a):
            where[b.start + a + i] = len(signals)
            signals.append(rows[i])
            sigma.append(stdev(moves[i - VOL_DAYS:i]))
    return Track(b, where, signals, sigma)


# --- chọn đồng -----------------------------------------------------------------------------------


def month_starts(first: int = START, end: int = END) -> list[int]:
    out, d = [], date_of(first)
    while day_of(d) <= end:
        out.append(day_of(d))
        d = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
    return out


def eligible(b: Daily, day: int) -> float:
    """Giá trị giao dịch trung vị 30 ngày trước ``day``; 0 nếu chưa đủ điều kiện.

    Hợp đồng đã đóng đúng lúc sang ``day`` (không còn giao dịch) thì không chọn; còn ``day`` chỉ
    thiếu dòng thì vẫn chọn, để ``build`` đếm là thiếu dữ liệu."""
    i = day - b.start
    if i < AGE or i >= len(b.state) or b.state[i] == QUIET or any(
            s != TRADED for s in b.state[i - AGE:i]):
        return 0.0
    m = median(b.quote[i - VOLUME_DAYS:i])
    return m if m >= MIN_VOLUME else 0.0


def choose(bars: Mapping[str, Daily], day: int, n: int = BASE.coins) -> list[str]:
    ranked = sorted((-v, s) for s, b in bars.items() if (v := eligible(b, day)))
    return [s for _, s in ranked[:n]]


def last_day(b: Daily, a: int, z: int) -> int | None:
    """Ngày giao dịch cuối của đồng trong tháng ``[a, z)``; ``None`` nếu mất nến giữa chừng."""
    days = [d for d in range(a, z) if b.traded(d)]
    if not days or days != list(range(a, days[-1] + 1)):
        return None
    after = days[-1] + 1 - b.start
    # Hết giao dịch trước cuối tháng mà không có dòng nào nữa là hợp đồng đóng; có lại ở tháng sau
    # sau một quãng thiếu dòng thì là mất nến.
    if days[-1] + 1 < z and after < len(b.state) and b.state[after] == MISSING:
        return None
    return days[-1]


def funding_ok(hours: Sequence[int], a: int, last: int) -> bool:
    """Không quãng nào quá 8 giờ thiếu funding, từ 00:00 ngày ``a`` tới hết ngày ``last``."""
    inside = [h for h in hours if a * 24 <= h <= (last + 1) * 24]
    marks = [a * 24, *inside, (last + 1) * 24]
    return all(y - x <= FUNDING_GAP for x, y in zip(marks, marks[1:], strict=False))


class Month(NamedTuple):
    first: int
    end: int
    coins: tuple[str, ...]  # theo thứ tự giá trị giao dịch
    dropped: tuple[str, ...]  # đáng lẽ được chọn nhưng thiếu dữ liệu


@dataclass(frozen=True)
class Market:
    tracks: Mapping[str, Track]
    months: Sequence[Month]
    funding: Mapping[str, Mapping[int, Sequence[float]]]  # đồng → ngày đang giữ → các tỉ lệ


def by_day(rates: Mapping[int, float]) -> dict[int, list[float]]:
    """Kỳ 00:00 thuộc về ngày vừa hết."""
    out: dict[int, list[float]] = {}
    for h, x in sorted(rates.items()):
        out.setdefault((h - 1) // 24, []).append(x)
    return out


def build(bars: Mapping[str, Daily], rates: Mapping[str, Mapping[int, float]],
          first: int = START, end: int = END) -> Market:
    starts, months = month_starts(first, end), []
    for a, z in zip(starts, starts[1:], strict=False):
        keep, drop = [], []
        for s in choose(bars, a):
            last = last_day(bars[s], a, z)
            good = last is not None and funding_ok(sorted(rates.get(s, ())), a, last)
            (keep if good else drop).append(s)
        months.append(Month(a, z, tuple(keep), tuple(drop)))
    used = {s for m in months for s in m.coins}
    return Market({s: track(bars[s]) for s in sorted(used)}, months,
                  {s: by_day(rates[s]) for s in sorted(used)})


# --- chạy danh mục -------------------------------------------------------------------------------


@dataclass
class Holding:
    """Một lượt giữ: các ngày liền nhau một đồng được giữ cùng một chiều."""
    symbol: str
    side: int
    first: int
    last: int
    pnl: float = 0.0  # tổng các phần lãi lỗ ngày, trên vốn đầu ngày
    funding: float = 0.0
    stops: int = 0


@dataclass
class Result:
    first: int
    daily: list[float] = field(default_factory=list)
    gross: list[float] = field(default_factory=list)
    risk: list[float] = field(default_factory=list)
    holdings: list[Holding] = field(default_factory=list)
    traded: float = 0.0  # tổng giá trị đã khớp trên vốn
    costs: float = 0.0
    capped: int = 0


def unit_loss(stop: float) -> float:
    """Lỗ trên một đồng vị thế khi vào rồi chạm SL, gồm phí và trượt giá dự tính của luật gốc."""
    return stop + (1 + stop) * (BASE.stop_slip + FEE) + BASE.slip + FEE


def simulate(market: Market, rule: Rule = BASE, shift: int = 0) -> Result:
    """Cả danh mục, từng ngày. ``shift``: dời tín hiệu của mỗi đồng đi bấy nhiêu ngày, xoay vòng
    trong chính quãng đời của nó; độ dao động, giá, funding và danh sách đồng giữ nguyên."""
    pick = [WINDOWS.index(n) for n in rule.windows]
    out = Result(market.months[0].first)
    equity = 1.0
    units: dict[str, float] = {}
    open_: dict[str, Holding] = {}
    mark: dict[str, float] = {}

    def signal(tr: Track, at: int) -> tuple[int, ...]:
        if rule.hold:
            return (1,)
        got = tr.signals[(at - shift) % len(tr.signals)]
        got = tuple(got[j] for j in pick)
        return tuple(max(x, 0) for x in got) if rule.long_only else got

    final = market.months[-1].end - 1
    for month in market.months:
        members = month.coins[:rule.coins]
        for day in range(month.first, month.end):
            base = equity
            now: dict[str, float] = {}
            for s, u in units.items():  # giá nhảy từ lúc đóng hôm trước tới lúc mở
                b = market.tracks[s].bars
                price = b.open[day - b.start]
                got = u * (price - mark[s])
                open_[s].pnl += got / base
                equity += got
                now[s] = u * price
            at_open = equity
            want: dict[str, tuple[float, bool, float]] = {}
            total = 0.0
            for s in members:
                tr = market.tracks[s]
                if not tr.bars.traded(day):
                    continue
                at = tr.where[day - 1]
                sd, sig = tr.sigma[at], signal(tr, at)
                stop = rule.stop * sd
                size = 0.0
                if stop <= MAX_STOP:
                    full = min(VOL_TARGET / (sd * YEAR), MAX_SIZE) if sd else MAX_SIZE
                    size = full / rule.coins * sum(sig) / len(sig)
                want[s] = (size, sig != signal(tr, at - 1), stop)
                total += abs(size) * unit_loss(stop)
            scale = min(1.0, rule.cap / total) if total else 1.0
            out.capped += scale < 1
            target = {s: want[s][0] * scale if s in want else 0.0 for s in {**now, **want}}
            new: dict[str, float] = {}
            for s, x in target.items():
                current = now.get(s, 0.0) / at_open
                move = x * current <= 0 or want[s][1] or abs(x - current) > BAND * abs(x)
                new[s] = x if move else current
            if sum(abs(w) * unit_loss(want[s][2]) for s, w in new.items() if w) > rule.cap:
                # Giữ nguyên cỡ cũ làm rủi ro vượt trần: cắt phần thừa về đúng cỡ.
                new = {s: target[s] if abs(w) > abs(target[s]) else w for s, w in new.items()}
            gross = risk = 0.0
            units, mark = {}, {}
            for s, w in new.items():
                current = now.get(s, 0.0) / at_open
                h = open_.get(s)
                flip = w * current <= 0
                cost = (rule.slip + FEE) * at_open
                if h is not None and current:  # phần giảm hoặc đóng của lượt đang giữ
                    paid = (abs(current) if flip else abs(w - current)) * cost
                    h.pnl -= paid / base
                    equity -= paid
                    out.costs += paid / base
                out.traded += abs(w - current)
                if not w:
                    continue
                side = 1 if w > 0 else -1
                if h is None or h.side != side or h.last < day - 1:
                    h = open_[s] = Holding(s, side, day, day)
                    out.holdings.append(h)
                h.last = day
                if flip:
                    paid = abs(w) * cost
                    h.pnl -= paid / base
                    equity -= paid
                    out.costs += paid / base
                b = market.tracks[s].bars
                i, stop = day - b.start, want[s][2]
                price, value = b.open[i], w * at_open
                gross += abs(w)
                risk += abs(w) * unit_loss(stop)
                hit = rule.use_stop and (b.low[i] <= price * (1 - stop) if side > 0
                                         else b.high[i] >= price * (1 + stop))
                closing = day == final or not b.traded(day + 1)
                leave = None
                if hit:
                    leave = price * (1 - side * stop) * (1 - side * rule.stop_slip)
                    h.stops += 1
                elif closing:
                    slip = rule.slip if day == final else rule.stop_slip
                    leave = b.close[i] * (1 - side * slip)
                got = value * ((leave or b.close[i]) / price - 1)
                if leave is not None:
                    got -= abs(value) * leave / price * FEE
                    out.traded += abs(w)
                    out.costs += abs(value) * leave / price * FEE / base
                paid = [-value * x for x in market.funding[s].get(day, ())]
                flow = sum(x for x in paid if x < 0 or not hit)
                h.funding += flow / base
                h.pnl += (got + flow) / base
                equity += got + flow
                if leave is None:
                    units[s], mark[s] = value / price, b.close[i]
            out.daily.append(equity / base - 1)
            out.gross.append(gross)
            out.risk.append(risk)
    return out


# --- thống kê và tám điều kiện -------------------------------------------------------------------


def compound(xs: Sequence[float]) -> float:
    e = 1.0
    for x in xs:
        e *= 1 + x
    return e - 1


def monthly(r: Result, months: Sequence[Month]) -> list[float]:
    return [compound(r.daily[m.first - r.first:m.end - r.first]) for m in months]


def weekly(r: Result) -> list[float]:
    """Theo tuần bắt đầu thứ Hai, 7 giờ sáng VN (DEC-58)."""
    groups: dict[int, list[float]] = {}
    for i, x in enumerate(r.daily):
        groups.setdefault((r.first + i + 3) // 7, []).append(x)  # 01/01/1970 là thứ Năm
    return [compound(g) for _, g in sorted(groups.items())]


def intercept(ys: Sequence[float], xs: Sequence[float]) -> tuple[float, float]:
    """Hồi quy ``y = a + b·x`` → ``(a, b)``."""
    n, mx, my = len(xs), sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum(x * x for x in xs) - n * mx * mx
    b = (sum(x * y for x, y in zip(xs, ys, strict=True)) - n * mx * my) / sxx if sxx > 1e-18 else 0
    return my - b * mx, b


def alpha_bound(ys: Sequence[float], xs: Sequence[float], level: float) -> dict[str, float]:
    """Cận dưới của phần lãi không giải thích được bằng ``xs``: bốc lại theo tháng, khoảng t."""
    a, b = intercept(ys, xs)
    n, tail, rng = len(xs), (1 - level) / 2, Random(SEED)
    pairs = list(zip(ys, xs, strict=True))
    got = sorted(intercept(*zip(*rng.choices(pairs, k=n), strict=True))[0]
                 for _ in range(delist.RESAMPLES))
    mx = fmean(xs)
    sxx = sum((x - mx) ** 2 for x in xs)
    s2 = sum((y - a - b * x) ** 2 for y, x in pairs) / (n - 2)
    t = a - t_quantile(1 - tail, n - 2) * sqrt(s2 * (1 / n + mx * mx / sxx))
    boot = got[int(delist.RESAMPLES * tail)]
    return {"alpha": a, "beta": b, "bootstrap": boot, "t": t, "low": min(boot, t)}


def shifts() -> list[int]:
    rng = Random(SEED)
    return [rng.randrange(MIN_SHIFT, MAX_SHIFT + 1) for _ in range(SHIFTS)]


def without_best(r: Result) -> tuple[float, float]:
    """Tổng lãi sau khi bỏ đồng tốt nhất; và, riêng rẽ, sau khi bỏ 1 % lượt giữ tốt nhất."""
    coins: Counter[str] = Counter()
    for h in r.holdings:
        coins[h.symbol] += h.pnl
    if not coins:
        return 0.0, 0.0
    ranked = sorted((h.pnl for h in r.holdings), reverse=True)
    return sum(coins.values()) - max(coins.values()), sum(ranked[ceil(len(ranked) / 100):])


def verdict(market: Market, base: Result, doubled: Result, hold: Result,
            shifted: Sequence[float]) -> dict[str, Any]:
    """Tám điều kiện của DEC-69. ``shifted``: lãi trung bình tháng của các lần dời tín hiệu."""
    ms = market.months
    got = monthly(base, ms)
    kept, lost = sum(len(m.coins) for m in ms), sum(len(m.dropped) for m in ms)
    dropped = lost / (kept + lost) if kept + lost else 1.0
    enough = len(ms) >= MIN_MONTHS and dropped <= MAX_DROPPED
    if not enough or len(shifted) != SHIFTS:
        return {"result": "KHÔNG ĐẠT, thiếu dữ liệu", "passed": False, "checks": {"1_data": False},
                "months": len(ms), "dropped": dropped}
    if not all(map(isfinite, [*base.daily, *doubled.daily, *hold.daily, *shifted])):
        raise ValueError("có kết quả không phải số")
    mean, main = fmean(got), lower_bound(got, 0.99)
    alpha = alpha_bound(got, monthly(hold, ms), 0.95)
    late = [x for x, m in zip(got, ms, strict=True) if m.first >= RECENT]
    recent = sum(late) * 12 / len(late)
    beaten = sum(x < mean for x in shifted) / len(shifted)
    no_coin, no_runs = without_best(base)
    twice = fmean(monthly(doubled, ms))
    day, week, fall = min(base.daily), min(weekly(base)), drawdown(base.daily)
    checks = {"1_data": True, "2_ci99": main["low"] > 0, "3_alpha_ci95": alpha["low"] > 0,
              "4_shifted": beaten > 0.99, "5_recent": recent >= MIN_YEARLY,
              "6_without_best": no_coin > 0 and no_runs > 0, "7_double_slip": twice > 0,
              "8_losses": (day >= -MAX_DAY_LOSS and week >= -MAX_WEEK_LOSS
                           and fall <= MAX_DRAWDOWN)}
    ok = all(checks.values())
    return {"result": "ĐẠT" if ok else "KHÔNG ĐẠT", "passed": ok, "checks": checks,
            "months": len(ms), "coin_months": kept, "dropped": dropped,
            "monthly_mean": mean, "yearly": mean * 12, "ci99": main, "alpha_ci95": alpha,
            "hold_yearly": fmean(monthly(hold, ms)) * 12, "beaten": beaten,
            "recent_yearly": recent, "without_best_coin": no_coin, "without_best_runs": no_runs,
            "double_slip_yearly": twice * 12, "worst_day": day, "worst_week": week,
            "drawdown": fall}


def describe(r: Result) -> dict[str, Any]:
    n, sd = len(r.daily), stdev(r.daily)
    hs = r.holdings
    return {"yearly": sum(r.daily) * 365 / n, "volatility": sd * YEAR,
            "sharpe": fmean(r.daily) / sd * YEAR if sd else 0.0, "drawdown": drawdown(r.daily),
            "worst_day": min(r.daily), "long": sum(h.pnl for h in hs if h.side > 0) * 365 / n,
            "short": sum(h.pnl for h in hs if h.side < 0) * 365 / n,
            "funding": sum(h.funding for h in hs) * 365 / n, "costs": r.costs * 365 / n,
            "turnover": r.traded * 365 / n, "gross": fmean(r.gross), "gross_max": max(r.gross),
            "risk": fmean(r.risk), "risk_max": max(r.risk), "capped_days": r.capped / n,
            "runs": len(hs), "stops": sum(h.stops for h in hs)}


def report(market: Market, base: Result, hold: Result,
           variants: Mapping[str, Result]) -> dict[str, Any]:
    """Để đọc, không dùng để xét đạt hay chọn số."""
    years: dict[int, list[float]] = {}
    for i, x in enumerate(base.daily):
        years.setdefault(date_of(base.first + i).year, []).append(x)
    coins: Counter[str] = Counter()
    for h in base.holdings:
        coins[h.symbol] += h.pnl
    ranked = sorted(coins.items(), key=lambda x: (-x[1], x[0]))
    return {"base": describe(base), "hold": describe(hold),
            "years": {str(y): {"return": compound(xs), "days": len(xs)}
                      for y, xs in sorted(years.items())},
            "best_coins": ranked[:5], "worst_coins": ranked[-5:], "coins": len(ranked),
            "variants": {k: describe(v) for k, v in variants.items()},
            "months": [{"month": date_of(m.first).strftime("%Y-%m"), "return": x,
                        "coins": len(m.coins), "dropped": list(m.dropped)}
                       for m, x in zip(market.months, monthly(base, market.months), strict=True)]}
