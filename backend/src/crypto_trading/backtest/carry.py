"""Thu funding hai chân, bước 1: chọn lúc mở / đóng và bốn điều kiện đạt (BTE-07, DEC-52).

Luật: ``docs/thiet-ke/16-thu-funding-buoc-1.md``. Viết và khóa trước khi tải funding của các đồng.
Chỉ tính **tiền funding trừ phí**; chưa có chênh giá giữa hai chân, thanh lý hay ADL.

Giờ là số giờ từ epoch. Tỉ lệ là số nguyên, đơn vị 1e-12, nên so ngưỡng không có sai số làm tròn.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cached_property
from math import ceil
from random import Random
from statistics import fmean, median
from typing import Any

from crypto_trading.common.time import EPOCH

UNIT = 10**12
GRID = 8  # giờ: mọi quyết định ở 00:00, 08:00, 16:00 UTC, cũng là khoảng cách funding dài nhất
#: Phần của mỗi suất vốn đi vào vị thế: 2/3 mua Spot, 1/3 ký quỹ cho chân bán cùng giá trị (x2).
INVESTED = 2 / 3
RESAMPLES, SEED = 10_000, 20261223


def rate(text: str) -> int:
    """``"0.0003"`` → số nguyên 1e-12. Nhiều chữ số hơn thế → lỗi, không làm tròn."""
    x = Decimal(text) * UNIT
    if x != x.to_integral_value():
        raise ValueError(f"tỉ lệ quá nhiều chữ số: {text}")
    return int(x)


def hour_of(t: datetime) -> int:
    n, rest = divmod(t - EPOCH, timedelta(hours=1))
    if rest:
        raise ValueError("giờ phải tròn")
    return n


def time_of(hour: int) -> datetime:
    return EPOCH + timedelta(hours=hour)


def month_of(hour: int) -> int:
    t = time_of(hour)
    return t.year * 12 + t.month - 1


def _legs(slippage: str) -> int:
    """Phí một vòng: 2 lần khớp Spot 0,10 %, 2 lần Futures 0,05 %, trượt giá ở cả 4 lần."""
    return 2 * rate("0.001") + 2 * rate("0.0005") + 4 * rate(slippage)


COST = _legs("0.001")  # 0,70 %: đồng nhỏ
COST_LOW = _legs("0.0002")  # 0,38 %: mức BTC, ETH; chỉ để biết kết luận chắc tới đâu
START = hour_of(datetime(2020, 1, 1, tzinfo=UTC))
END = hour_of(datetime(2026, 12, 1, tzinfo=UTC))  # không gồm
MAIN = hour_of(datetime(2022, 1, 1, tzinfo=UTC))
RECENT = hour_of(datetime(2025, 1, 1, tzinfo=UTC))
MIN_MAIN, MIN_RECENT, MIN_TRIMMED = 0.08, 0.05, 0.05


@dataclass(frozen=True)
class Rule:
    enter: int = rate("0.0003")
    leave: int = rate("0.0001")
    days: int = 3
    slots: int = 5


BASE = Rule()
#: Mỗi lần đổi đúng một số. Chỉ để báo cáo, **không** dùng để xét hay chọn số.
VARIANTS = {
    "mở 0,02 %": Rule(enter=rate("0.0002")), "mở 0,05 %": Rule(enter=rate("0.0005")),
    "đóng 0 %": Rule(leave=0), "đóng 0,02 %": Rule(leave=rate("0.0002")),
    "trung bình 1 ngày": Rule(days=1), "trung bình 7 ngày": Rule(days=7),
    "3 đồng": Rule(slots=3), "10 đồng": Rule(slots=10)}


@dataclass(frozen=True)
class Coin:
    symbol: str
    hours: Sequence[int]  # giờ thu funding, tăng dần
    rates: Sequence[int]
    spot: frozenset[int]  # tháng có cặp Spot, theo ``month_of``

    def __post_init__(self) -> None:
        if len(self.hours) != len(self.rates) or any(
                b <= a for a, b in zip(self.hours, self.hours[1:], strict=False)):
            raise ValueError(f"{self.symbol}: giờ funding phải tăng dần, mỗi giờ một số")

    @cached_property
    def totals(self) -> list[int]:
        """``totals[i]`` = tổng ``i`` kỳ đầu."""
        out = [0]
        for r in self.rates:
            out.append(out[-1] + r)
        return out

    def paid(self, after: int, until: int) -> int:
        """Funding thu trong ``(after, until]``."""
        a, b = bisect_right(self.hours, after), bisect_right(self.hours, until)
        return self.totals[max(a, b)] - self.totals[a]

    def sums(self, days: int) -> dict[int, int]:
        """Giờ quyết định → tổng funding ``days`` ngày tới **và gồm** giờ đó. Không có mặt = chưa đủ
        dữ liệu: có chỗ cách nhau quá 8 giờ, kể cả ở đầu và cuối đoạn."""
        out, h, first, unbroken = {}, self.hours, 0, 0
        for i, t in enumerate(h):
            if i and t - h[i - 1] > GRID:
                unbroken = i
            if t % GRID:
                continue
            start = t - 24 * days
            while h[first] <= start:
                first += 1
            if unbroken <= first and h[first] - start <= GRID:
                out[t] = self.totals[i + 1] - self.totals[first]
        return out


@dataclass(frozen=True)
class Position:
    coin: Coin
    opened: int
    closed: int
    #: LOW: funding hết cao · SPOT: hết cặp Spot · DATA: funding đứt hoặc hợp đồng ngừng · END
    reason: str

    def net(self, cost: int, a: int = START, b: int = END) -> int:
        """Funding trừ phí phát sinh trong ``[a, b)``, trên giá trị vị thế. Phí: nửa lúc mở, nửa lúc
        đóng."""
        half = cost // 2
        return (self.coin.paid(max(self.opened, a - 1), min(self.closed, b - 1))
                - half * (a <= self.opened < b) - half * (a <= self.closed < b))

    def held(self, a: int, b: int) -> int:
        return max(0, min(self.closed, b) - max(self.opened, a))


def simulate(coins: Sequence[Coin], rule: Rule = BASE, *, start: int = START,
             end: int = END) -> list[Position]:
    """Đóng trước, mở sau. Không đổi đồng đang giữ lấy đồng khác. Lần quyết định cuối: đóng hết."""
    if start % GRID or end % GRID:
        raise ValueError("đoạn phải bắt đầu và kết thúc đúng giờ quyết định")
    by_name = {c.symbol: c for c in coins}
    if len(by_name) != len(coins):
        raise ValueError("trùng tên đồng")
    sums = {s: c.sums(rule.days) for s, c in by_name.items()}
    enter, leave = 3 * rule.days * rule.enter, 3 * rule.days * rule.leave
    ready: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for s, rows in sums.items():
        for t, x in rows.items():
            if x >= enter and month_of(t) in by_name[s].spot:
                ready[t].append((-x, s))  # cao nhất trước; bằng nhau thì theo tên
    held: dict[str, int] = {}
    out = []
    for t in range(start, end, GRID):
        last = t + GRID >= end
        for s in sorted(held):
            x = sums[s].get(t)
            reason = ("DATA" if x is None else "SPOT" if month_of(t) not in by_name[s].spot
                      else "LOW" if x < leave else "END" if last else None)
            if reason is not None:
                out.append(Position(by_name[s], held.pop(s), t, reason))
        if not last:
            for _, s in sorted(ready.get(t, ())):
                if len(held) >= rule.slots:
                    break
                if s not in held:
                    held[s] = t
    return sorted(out, key=lambda p: (p.opened, p.coin.symbol))


def yearly(total: float, a: int, b: int, slots: int) -> float:
    """Tổng funding trừ phí trên giá trị vị thế → phần trăm mỗi năm (365 ngày) trên toàn bộ vốn."""
    return total / UNIT * INVESTED / slots * 365 * 24 / (b - a)


def quarters(a: int, b: int) -> list[tuple[int, int]]:
    """Các quý cắt theo ``[a, b)``; quý cuối có thể thiếu."""
    out, t = [], time_of(a)
    while hour_of(t) < b:
        q = (t.month - 1) // 3 * 3 + 4
        end = datetime(t.year + q // 12, q % 12, 1, tzinfo=UTC)
        out.append((hour_of(t), min(b, hour_of(end))))
        t = end
    return out


def quarter_bootstrap(ps: Sequence[Position], cost: int, a: int, b: int, slots: int, *,
                      resamples: int = RESAMPLES, seed: int = SEED) -> tuple[float, float]:
    """Khoảng 99 % của lãi mỗi năm khi bốc lại **cả quý**: các lần mở gần nhau không độc lập."""
    groups = [(sum(p.net(cost, x, y) for p in ps), y - x) for x, y in quarters(a, b)]
    rng, got = Random(seed), []
    for _ in range(resamples):
        pick = rng.choices(groups, k=len(groups))
        got.append(yearly(sum(n for n, _ in pick), 0, sum(h for _, h in pick), slots))
    got.sort()
    return got[int(resamples * 0.005)], got[int(resamples * 0.995)]


def by_coin(ps: Sequence[Position], cost: int, a: int, b: int) -> list[tuple[str, int]]:
    """Đồng góp nhiều nhất trước."""
    out: Counter[str] = Counter()
    for p in ps:
        out[p.coin.symbol] += p.net(cost, a, b)
    return sorted(out.items(), key=lambda x: (-x[1], x[0]))


def trimmed(ps: Sequence[Position], cost: int, a: int, b: int) -> int:
    """Tổng còn lại sau khi bỏ đồng góp nhiều nhất rồi bỏ tiếp 1 % số lần mở tốt nhất (làm tròn lên,
    đếm trên mọi lần mở). Chỗ trống không được lấp bằng đồng khác."""
    live = [p for p in ps if p.closed >= a and p.opened < b]
    if not live:
        return 0
    top = by_coin(live, cost, a, b)[0][0]
    rest = sorted((p.net(cost, a, b) for p in live if p.coin.symbol != top), reverse=True)
    return sum(rest[ceil(len(live) / 100):])


def check(ps: Sequence[Position], cost: int, slots: int = BASE.slots) -> dict[str, Any]:
    """Bốn điều kiện của DEC-52."""
    def year(total: float, a: int) -> float:
        return yearly(total, a, END, slots)

    main = year(sum(p.net(cost, MAIN, END) for p in ps), MAIN)
    recent = year(sum(p.net(cost, RECENT, END) for p in ps), RECENT)
    low, high = quarter_bootstrap(ps, cost, MAIN, END, slots)
    rest = year(trimmed(ps, cost, MAIN, END), MAIN)
    checks = {"1_main": main >= MIN_MAIN, "2_recent": recent >= MIN_RECENT, "3_ci99": low > 0,
              "4_trimmed": rest >= MIN_TRIMMED}
    return {"checks": checks, "passed": all(checks.values()), "main": main, "recent": recent,
            "ci99": [low, high], "trimmed": rest}


def verdict(ps: Sequence[Position]) -> dict[str, Any]:
    """Chỉ mức phí 0,70 % quyết định. Mức 0,38 % chỉ cho biết kết luận chắc hay sát."""
    full, low = check(ps, COST), check(ps, COST_LOW)
    word = "ĐẠT" if full["passed"] else "KHÔNG ĐẠT, sát ngưỡng" if low["passed"] else "KHÔNG ĐẠT"
    return {"result": word, "passed": full["passed"], "cost_0.70": full, "cost_0.38": low}


def describe(ps: Sequence[Position], a: int, b: int, slots: int) -> dict[str, Any]:
    """Số liệu của các lần mở trong ``[a, b)``; tiền tính theo lúc phát sinh trong đoạn."""
    opened = [p for p in ps if a <= p.opened < b]
    out: dict[str, Any] = {
        "yearly": yearly(sum(p.net(COST, a, b) for p in ps), a, b, slots),
        "yearly_cost_0.38": yearly(sum(p.net(COST_LOW, a, b) for p in ps), a, b, slots),
        "opened": len(opened),
        "idle": 1 - sum(p.held(a, b) for p in ps) / (slots * (b - a))}
    if opened:
        nets, days = [p.net(COST) / UNIT for p in opened], [(p.closed - p.opened) / 24
                                                            for p in opened]
        out |= {"losing": sum(x <= 0 for x in nets) / len(nets), "best": max(nets),
                "worst": min(nets), "days_mean": fmean(days), "days_median": median(days),
                "reasons": dict(Counter(p.reason for p in opened))}
    return out


def report(coins: Sequence[Coin], ps: Sequence[Position],
           variants: Mapping[str, Rule] = VARIANTS) -> dict[str, Any]:
    """Để đọc, không dùng để xét đạt hay chọn số."""
    n = BASE.slots
    years = {str(y): (hour_of(datetime(y, 1, 1, tzinfo=UTC)),
                      min(END, hour_of(datetime(y + 1, 1, 1, tzinfo=UTC))))
             for y in range(2020, 2027)}
    ranked = by_coin([p for p in ps if p.closed >= MAIN], COST, MAIN, END)
    gone = {c.symbol for c in coins if not c.hours or month_of(c.hours[-1]) < month_of(END - 1)}
    out = {"main": describe(ps, MAIN, END, n),
           "years": {y: describe(ps, a, b, n) for y, (a, b) in years.items()},
           "top_coins": [[s, yearly(x, MAIN, END, n)] for s, x in ranked[:10]],
           "coins_used": len(ranked),
           "top3": yearly(sum(x for _, x in ranked[:3]), MAIN, END, n),
           "later_delisted": yearly(sum(x for s, x in ranked if s in gone), MAIN, END, n)}
    out["variants"] = {}
    for name, rule in variants.items():
        got = simulate(coins, rule)
        out["variants"][name] = {
            k: yearly(sum(p.net(COST, a, END) for p in got), a, END, rule.slots)
            for k, a in (("main", MAIN), ("recent", RECENT))} | {"opened": len(got)}
    return out
