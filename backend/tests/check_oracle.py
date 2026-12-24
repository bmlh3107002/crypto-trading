"""Chương trình đối chiếu cho ``risk/check.py``, viết riêng từ thiết kế 23 và 11.

Tính bằng phân số, không gọi hàm tính nào của hệ thống. Cố ý đi đường khác: vốn thử cả ba trường hợp
rồi lấy nhỏ nhất; khối lượng đếm theo bước; giá thanh lý giải trong từng bậc rồi kiểm có đúng nằm
trong bậc đó không; đòn bẩy thử hết từ 1 lên.
"""

from __future__ import annotations

from fractions import Fraction as F

FEE, SLIP_IN, SLIP_OUT, FUNDING = F(5, 10000), F(2, 10000), F(1, 1000), F(1, 1000)


def allowed(capital, risk, daily, weekly, held, today, week) -> dict[str, F]:
    """Mức còn lại theo từng luật, nhỏ nhất trong ba cách hiểu số vốn đã nhập."""
    capital, risk, daily, weekly, held, today, week = map(
        F, (capital, risk, daily, weekly, held, today, week))
    out: dict[str, list[F]] = {k: [] for k in ("PER_TRADE", "OPEN", "DAY", "WEEK")}
    for start_of_week in (capital,  # nhập từ đầu tuần
                          capital + (week - today),  # nhập sáng nay
                          capital + week):  # nhập vừa xong
        now = start_of_week - week
        this_morning = now + today
        out["PER_TRADE"].append(now * risk / 100)
        out["OPEN"].append(now * risk / 100 - held)
        out["DAY"].append(this_morning * daily / 100 - today - held)
        out["WEEK"].append(start_of_week * weekly / 100 - week - held)
    return {k: max(F(0), min(v)) for k, v in out.items()}


def liquidation(long: bool, qty: F, fill: F, wallet: F, brackets) -> F | None:
    found = []
    for b in brackets:
        lo, hi, mmr, cum = F(b.floor), F(b.cap), F(b.mmr), F(b.cum)
        # Mua: wallet + qty·(P − fill) = qty·P·mmr − cum. Bán: wallet + qty·(fill − P) = …
        p = (qty * fill - wallet - cum) / (qty * (1 - mmr)) if long else \
            (qty * fill + wallet + cum) / (qty * (1 + mmr))
        if p > 0 and lo <= qty * p < hi:
            found.append(p)
    return (max if long else min)(found) if found else None


def order(long: bool, entry, stop, room: F, max_leverage: int, rules, brackets):
    """``("SMALL", mức cần)``, ``("FAR",)`` hoặc ``(qty, đòn bẩy, thanh lý, lỗ)``."""
    entry, stop = F(entry), F(stop)
    fill = entry * (1 + SLIP_IN if long else 1 - SLIP_IN)
    out = stop * (1 - SLIP_OUT if long else 1 + SLIP_OUT)
    one = (fill - out if long else out - fill) + (fill + out) * FEE + max(fill, out) * FUNDING
    step = max(F(rules.step_size), F(rules.market_step_size))
    smallest = 1
    while smallest * step < max(F(rules.min_qty), F(rules.market_min_qty)) or \
            smallest * step * entry * (1 - SLIP_IN) < F(rules.min_notional):
        smallest += 1
    steps = min(room / one, F(rules.max_qty), F(rules.market_max_qty)) // step
    if steps < smallest:
        return "SMALL", smallest * step * one
    qty = steps * step
    value = qty * fill
    top = next(b.max_leverage for b in brackets if F(b.floor) <= value < F(b.cap))
    best = None
    for lev in range(1, min(max_leverage, top) + 1):
        wallet = value / lev - value * FUNDING
        liq = liquidation(long, qty, fill, wallet, brackets)
        far = liq is None or abs(fill - liq) >= abs(fill - stop) * 3 / 2
        if far and (liq is None or (liq < fill) == long):
            best = lev, liq
    if best is None:
        return ("FAR",)
    return qty, best[0], best[1], qty * one
