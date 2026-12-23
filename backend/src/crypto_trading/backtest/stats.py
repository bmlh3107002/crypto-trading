"""Thống kê và năm điều kiện đạt của DEC-44 (BTE-03). Viết trước khi có dữ liệu."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from math import sqrt
from random import Random
from statistics import fmean, stdev
from typing import Any

from crypto_trading.backtest.data import minute_of, time_of
from crypto_trading.backtest.engine import Trade
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk import policy
from crypto_trading.risk.sizing import Costs, Refused, size_order

MIN_TRADES = 400
MAX_DRAWDOWN = 0.30
RISK_LEVELS = (Decimal(2), Decimal(1), Decimal("0.5"))
RESAMPLES, SEED = 10_000, 20261223


def summary(trades: Sequence[Trade]) -> dict[str, Any]:
    r = [t.r for t in trades]
    if len(r) < 2:
        return {"n": len(r), "mean": r[0] if r else None}
    mean, sd = fmean(r), stdev(r)
    half = 1.96 * sd / sqrt(len(r))
    wins = [x for x in r if x > 0]
    return {"n": len(r), "mean": mean, "sd": sd, "low": mean - half, "high": mean + half,
            "win_rate": len(wins) / len(r), "avg_win": fmean(wins) if wins else None,
            "avg_loss": fmean([x for x in r if x <= 0]) if len(wins) < len(r) else None,
            "best": max(r), "worst": min(r), "total": sum(r),
            "gross": fmean(t.gross_r for t in trades)}


def month_bootstrap(trades: Sequence[Trade], *, resamples: int = RESAMPLES,
                    seed: int = SEED) -> tuple[float, float]:
    """Khoảng 95 % của trung bình khi bốc lại **cả tháng**: các lệnh gần nhau không độc lập."""
    months: dict[tuple[int, int], list[float]] = {}
    for t in trades:
        at = time_of(t.entry)
        months.setdefault((at.year, at.month), []).append(t.r)
    groups, rng = [(sum(v), len(v)) for v in months.values()], Random(seed)
    means = []
    for _ in range(resamples):
        pick = rng.choices(groups, k=len(groups))
        means.append(sum(a for a, _ in pick) / sum(n for _, n in pick))
    means.sort()
    return means[int(resamples * 0.025)], means[int(resamples * 0.975)]


@dataclass(frozen=True)
class Equity:
    final: float  # số lần vốn ban đầu
    drawdown: float  # sụt sâu nhất, tính cả lãi / lỗ chưa chốt ở mỗi lần nến H4 đóng
    realized_drawdown: float  # chỉ tính lúc lệnh đã đóng
    losing_streak: int
    refused: int
    #: Số lệnh vào khi lỗ trong ngày / tuần (UTC) đã chạm ngưỡng dừng, tức là bot thật sẽ không vào.
    past_daily_stop: int
    past_weekly_stop: int


def _worst(path: Sequence[float]) -> float:
    peak, worst = path[0], 0.0
    for x in path:
        peak = max(peak, x)
        worst = max(worst, 1 - x / peak)
    return worst


def equity(trades: Sequence[Trade], risk_percent: Decimal, *, rules: Mapping[str, SymbolRules],
           tables: Mapping[str, MarginTable], costs: Costs = policy.COSTS,
           capital: float = 10_000.0, max_leverage: int = policy.MAX_LEVERAGE) -> Equity:
    """Vốn chạy theo từng lệnh, khối lượng tính bằng đúng ``size_order``."""
    now, live, done = capital, [capital], [capital]
    closed: list[tuple[int, float]] = []  # (phút ra, vốn sau đó)
    refused = streak = longest = day = week = 0

    def at(minute: int) -> float:
        return next((v for m, v in reversed(closed) if m < minute), capital)

    for t in trades:
        money = Decimal(repr(round(now, 6)))
        got = size_order(side=t.side, entry=Decimal(repr(t.price)), stop=t.stop,
                         risk_budget=money * risk_percent / 100, available=money,
                         max_leverage=max_leverage, costs=costs, rules=rules[t.symbol],
                         table=tables[t.symbol])
        if isinstance(got, Refused):
            refused += 1
            continue
        start = time_of(t.entry).replace(hour=0, minute=0)
        monday = start - timedelta(days=start.weekday())
        day += now <= at(minute_of(start)) * (1 - float(policy.DAILY_LOSS_PERCENT) / 100)
        week += now <= at(minute_of(monday)) * (1 - float(policy.WEEKLY_LOSS_PERCENT) / 100)
        qty = float(got.qty)
        live += [now + qty * (t.side.sign * (c - t.entry_fill) - t.fees / 2) for c in t.closes]
        now += qty * t.net
        live.append(now)
        done.append(now)
        closed.append((t.exit, now))
        streak = streak + 1 if t.net <= 0 else 0
        longest = max(longest, streak)
        if now <= 0:
            break
    return Equity(now / capital, _worst(live), _worst(done), longest, refused, day, week)


def verdict(trades: Sequence[Trade], doubled: Sequence[Trade],
            segment: Callable[[Trade], str], drawdowns: Mapping[str, float]) -> dict[str, Any]:
    """Năm điều kiện, đúng thứ tự trong DEC-44. ``None`` hoặc thiếu lệnh → không đạt."""
    def mean(rows: Sequence[Trade]) -> float | None:
        return fmean(t.r for t in rows) if rows else None

    s = summary(trades)
    boot = month_bootstrap(trades) if len(trades) >= 2 else (None, None)
    lows = (s.get("low"), boot[0])
    parts = {k: mean([t for t in trades if segment(t) == k]) for k in ("B", "C")}
    twice = mean(doubled)
    usable = [k for k, v in drawdowns.items() if v <= MAX_DRAWDOWN]
    checks = {
        "1_enough_trades": len(trades) >= MIN_TRADES,
        "2_mean_above_zero": all(x is not None and x > 0 for x in lows),
        "3_both_recent_parts": all(x is not None and x > 0 for x in parts.values()),
        "4_double_slippage": twice is not None and twice > 0,
        "5_drawdown": bool(usable)}
    return {"checks": checks, "passed": all(checks.values()), "mean_ci": [s.get("low"),
            s.get("high")], "month_ci": list(boot), "parts": parts, "double_slippage": twice,
            "usable_risk_percent": usable}
