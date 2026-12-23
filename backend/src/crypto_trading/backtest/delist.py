"""Bán đồng vừa bị báo gỡ (BTE-09, DEC-65, DEC-66).

Luật: ``docs/thiet-ke/21-ban-dong-bi-bao-go.md``.

Hàm thuần: không đọc file, không gọi sàn. Giờ là số phút từ 1970. Lãi của một lệnh là phần của
**giá trị lúc vào**, sau phí, trượt giá và funding. Đơn vị thống kê là **đợt** (một ngày báo).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import exp, isfinite, lgamma, log, pi, sqrt
from random import Random
from statistics import fmean, median, stdev
from typing import Any, NamedTuple

from crypto_trading.backtest.data import MISSING, TRADED, Minutes, minute_of, time_of

FEE = 0.0005
RISK = 0.02  # của cả đợt
HOUR, DAY = 60, 1440
PATIENCE = 60  # phút: chờ giao dịch đầu tiên lúc vào, lúc ra; quãng thiếu nến dài nhất chấp nhận
FUNDING_GAP = 8  # giờ
CONTROLS, VOLUME_DAYS, QUIET_DAYS = 10, 30, 30
RECENT, END = (minute_of(datetime(y, m, 1, tzinfo=UTC)) for y, m in ((2025, 1), (2026, 12)))
MIN_TRADES, MIN_BATCHES = 60, 24
MIN_YEARLY, MAX_BATCH_LOSS, MAX_DRAWDOWN = 0.05, 0.03, 0.30
RESAMPLES, SEED = 100_000, 21


@dataclass(frozen=True)
class Rule:
    slip: float = 0.003
    stop_slip: float = 0.01
    stop: float = 0.40
    early: int = 0  # ra sớm hơn bao nhiêu phút (chỉ để báo cáo)


BASE = Rule()
DOUBLED = Rule(slip=0.006, stop_slip=0.02)
VARIANTS = {"sl_25": Rule(stop=0.25), "sl_60": Rule(stop=0.60), "ra_som_1_ngay": Rule(early=DAY)}


@dataclass(frozen=True)
class Event:
    symbol: str
    announced: int
    enter: int
    leave: int
    by_spot: bool  # ra theo giờ Spot đóng, không phải giờ hợp đồng đóng

    @property
    def batch(self) -> int:
        return self.announced // DAY


class Bars(NamedTuple):
    """Nến liền nhau, mỗi nến ``step`` phút. ``state`` như ``backtest.data``."""
    start: int
    step: int
    open: Sequence[float]
    high: Sequence[float]
    close: Sequence[float]
    state: Sequence[int]


@dataclass(frozen=True)
class Trade:
    event: Event
    symbol: str  # khác ``event.symbol`` nếu là đồng so sánh
    opened: int
    closed: int
    entry: float
    exit: float
    stopped: bool
    funding: float  # bên bán nhận (+) hoặc trả (−)
    net: float


def bars(m: Minutes) -> Bars:
    return Bars(m.start, 1, m.open, m.high, m.close, m.state)


def weight(rule: Rule = BASE) -> float:
    """Tổng giá trị vị thế của một đợt trên vốn, để chạm SL hết thì lỗ đúng ``RISK``."""
    up = (1 + rule.stop) * (1 + rule.stop_slip)
    return RISK / (up - 1 + FEE * (1 + up))


def short(event: Event, symbol: str, b: Bars, rates: Mapping[int, float],
          rule: Rule = BASE) -> Trade | str:
    """Một lệnh bán, hoặc lý do không tính được. ``rates``: giờ → tỉ lệ funding."""
    wait = PATIENCE // b.step
    first, last = ((t - b.start) // b.step for t in (event.enter, event.leave - rule.early))
    if first < 0 or last + wait > len(b.state) or last <= first:
        return "NGOÀI DỮ LIỆU"
    at = next((i for i in range(first, first + wait) if b.state[i] == TRADED), None)
    if at is None:
        return "KHÔNG VÀO ĐƯỢC"
    entry = b.open[at] * (1 - rule.slip)
    opened = max(event.enter, b.start + at * b.step)
    level, paid, seen, price, gap = entry * (1 + rule.stop), 0.0, opened // HOUR, b.open[at], 0
    for i in range(at, last + wait):
        t = b.start + i * b.step
        if b.state[i] != MISSING:
            price, gap = b.open[i], 0
        else:
            gap += b.step
            if gap > PATIENCE:
                return "THIẾU NẾN"
        if t > opened and t % HOUR == 0 and t // HOUR in rates:
            if t // HOUR - seen > FUNDING_GAP:
                return "THIẾU FUNDING"
            seen = t // HOUR
            paid += rates[seen] * price / entry
            level = min(level, entry * (1 + rule.stop + paid))
        if b.state[i] == TRADED:
            hit = b.open[i] >= level or (i < last and b.high[i] >= level)
            if hit or i >= last:
                if t // HOUR - seen > FUNDING_GAP:
                    return "THIẾU FUNDING"
                out = max(level, b.open[i]) * (1 + rule.stop_slip) if hit else (
                    b.open[i] * (1 + rule.slip))
                net = 1 - out / entry - FEE * (1 + out / entry) + paid
                return Trade(event, symbol, opened, t, entry, out, hit, paid, net)
        if b.state[i] != MISSING:
            price = b.close[i]
    return "KHÔNG RA ĐƯỢC"


def nearest(target: str, day: int, volumes: Mapping[str, Mapping[int, float]],
            notices: Mapping[str, Sequence[int]]) -> list[str]:
    """Các đồng có giá trị giao dịch 30 ngày **trước ngày báo** gần nhất với đồng bị gỡ. Đồng có
    ngày không giao dịch, hoặc bị báo gỡ trong 30 ngày trước hay sau, thì không được chọn."""
    def total(s: str) -> float:
        days = [volumes[s].get(d, 0.0) for d in range(day - VOLUME_DAYS, day)]
        return sum(days) if min(days) > 0 else 0.0

    base = total(target)
    if not base:
        raise ValueError(f"{target}: không đủ {VOLUME_DAYS} ngày giao dịch trước ngày báo")
    near = sorted((abs(log(v / base)), s) for s in volumes if s != target
                  and all(abs(n // DAY - day) > QUIET_DAYS for n in notices.get(s, ()))
                  and (v := total(s)))
    if len(near) < CONTROLS:
        raise ValueError(f"{target}: chỉ có {len(near)} đồng để so sánh")
    return [s for _, s in near[:CONTROLS]]


# --- thống kê theo đợt ---------------------------------------------------------------------------


def by_batch(trades: Sequence[Trade]) -> dict[int, float]:
    """Trung bình các đồng trong đợt. Với nhóm so sánh: trung bình trong từng đồng bị gỡ trước."""
    out: dict[int, dict[str, list[float]]] = {}
    for t in trades:
        out.setdefault(t.event.batch, {}).setdefault(t.event.symbol, []).append(t.net)
    return {d: fmean(fmean(x) for x in g.values()) for d, g in sorted(out.items())}


def t_quantile(p: float, df: int) -> float:
    """Phân vị của phân phối t, ``p`` > 0,5: tích phân Simpson rồi chia đôi."""
    c = exp(lgamma((df + 1) / 2) - lgamma(df / 2)) / sqrt(df * pi)

    def area(x: float, n: int = 2000) -> float:
        h = x / n
        ys = [(1 + (i * h) ** 2 / df) ** (-(df + 1) / 2) for i in range(n + 1)]
        return c * h / 3 * (ys[0] + ys[-1] + 4 * sum(ys[1:-1:2]) + 2 * sum(ys[2:-1:2]))

    lo, hi = 0.0, 100.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if area(mid) < p - 0.5 else (lo, mid)
    return (lo + hi) / 2


def lower_bound(xs: Sequence[float], level: float) -> dict[str, float]:
    """Cận dưới của khoảng tin cậy hai phía: bốc lại, khoảng t, và số thấp hơn."""
    tail, rng, n = (1 - level) / 2, Random(SEED), len(xs)
    means = sorted(sum(rng.choices(xs, k=n)) / n for _ in range(RESAMPLES))
    boot = means[int(RESAMPLES * tail)]
    t = fmean(xs) - t_quantile(1 - tail, n - 1) * stdev(xs) / sqrt(n)
    return {"bootstrap": boot, "t": t, "low": min(boot, t)}


def drawdown(results: Sequence[float]) -> float:
    """Sụt sâu nhất của vốn khi cộng dồn từng đợt."""
    worst, equity, peak = 0.0, 1.0, 1.0
    for x in results:
        equity *= 1 + x
        peak = max(peak, equity)
        worst = max(worst, 1 - equity / peak)
    return worst


def without_best(trades: Sequence[Trade]) -> tuple[float, float]:
    """Trung bình mỗi đợt sau khi bỏ hai đợt tốt nhất; và, riêng rẽ, sau khi bỏ một lệnh, chọn lệnh
    mà thiếu nó thì trung bình thấp nhất."""
    kept = sorted(by_batch(trades).values())[:-2]
    rest = [by_batch([*trades[:i], *trades[i + 1:]]) for i in range(len(trades))]
    return fmean(kept) if kept else 0.0, min(fmean(x.values()) if x else 0.0 for x in rest)


def verdict(trades: Sequence[Trade], doubled: Sequence[Trade],
            controls: Sequence[Trade]) -> dict[str, Any]:
    """Bảy điều kiện của DEC-66."""
    mine, other = by_batch(trades), by_batch(controls)
    if len(trades) < MIN_TRADES or len(mine) < MIN_BATCHES or set(other) != set(mine):
        return {"result": "KHÔNG ĐẠT, thiếu dữ liệu", "passed": False,
                "checks": {"1_data": False}, "trades": len(trades), "batches": len(mine),
                "batches_with_controls": len(set(other) & set(mine))}
    if not all(isfinite(x) for x in (*mine.values(), *other.values())):
        raise ValueError("có kết quả không phải số")
    capital = {d: x * weight() for d, x in mine.items()}
    first = {t.event.batch: t.event.enter for t in trades}
    recent = sum(x for d, x in capital.items() if first[d] >= RECENT) * 365 * DAY / (END - RECENT)
    main, diff = lower_bound(list(mine.values()), 0.99), lower_bound(
        [mine[d] - other[d] for d in mine], 0.95)
    trimmed, no_best = without_best(trades)
    twice = fmean(by_batch(doubled).values())
    loss, fall = -min(capital.values()), drawdown(list(capital.values()))
    checks = {"1_data": True, "2_ci99": main["low"] > 0, "3_controls_ci95": diff["low"] > 0,
              "4_recent": recent >= MIN_YEARLY, "5_without_best": trimmed > 0 and no_best > 0,
              "6_double_slip": twice > 0,
              "7_losses": loss <= MAX_BATCH_LOSS and fall <= MAX_DRAWDOWN}
    ok = all(checks.values())
    return {"result": "ĐẠT" if ok else "KHÔNG ĐẠT", "passed": ok, "checks": checks,
            "trades": len(trades), "batches": len(mine), "mean": fmean(mine.values()),
            "ci99": main, "controls_mean": fmean(other.values()), "controls_ci95": diff,
            "recent_yearly": recent, "without_two_best_batches": trimmed,
            "without_best_trade": no_best, "double_slip_mean": twice,
            "worst_batch_on_capital": -loss, "drawdown": fall, "weight": weight()}


def describe(trades: Sequence[Trade]) -> dict[str, Any]:
    if not trades:
        return {"trades": 0}
    nets, groups = [t.net for t in trades], by_batch(trades)
    return {"trades": len(trades), "batches": len(groups), "mean_batch": fmean(groups.values()),
            "mean_trade": fmean(nets), "median_trade": median(nets), "best": max(nets),
            "worst": min(nets), "winning": sum(x > 0 for x in nets) / len(nets),
            "stopped": sum(t.stopped for t in trades), "funding": fmean(t.funding for t in trades)}


def report(trades: Sequence[Trade], controls: Sequence[Trade],
           variants: Mapping[str, Sequence[Trade]]) -> dict[str, Any]:
    """Để đọc, không dùng để xét đạt hay chọn số."""
    years = Counter(time_of(t.event.enter).year for t in trades)
    other = by_batch(controls)
    return {"all": describe(trades), "controls": describe(controls),
            "years": {str(y): describe([t for t in trades if time_of(t.event.enter).year == y])
                      for y in sorted(years)},
            "by_spot": describe([t for t in trades if t.event.by_spot]),
            "by_contract": describe([t for t in trades if not t.event.by_spot]),
            "variants": {k: describe(v) for k, v in variants.items()},
            "batches": [{"day": time_of(d * DAY).date().isoformat(), "mean": x,
                         "controls": other.get(d),
                         "coins": sorted(t.symbol for t in trades if t.event.batch == d)}
                        for d, x in by_batch(trades).items()]}
