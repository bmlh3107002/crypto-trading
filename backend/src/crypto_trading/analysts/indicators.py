"""Chỉ báo kỹ thuật thuần (TEC-01). Tính bằng float: chỉ để mô tả, không dùng cho giá đặt lệnh.

Nguồn: gold_trading@72b7dd2 ``analysts/indicators.py`` (EMA, RSI, ATR, ADX).

Quy ước: kết quả cùng độ dài với input; vị trí chưa đủ dữ liệu (warm-up) là ``None``.
"""

from __future__ import annotations

from collections.abc import Sequence


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """EMA chuẩn: khởi tạo bằng SMA của ``period`` giá trị đầu, alpha = 2 / (period + 1)."""
    if period < 1:
        raise ValueError("period phải >= 1")
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = alpha * values[i] + (1 - alpha) * prev
        out[i] = prev
    return out


def rsi(values: Sequence[float], period: int = 14) -> list[float | None]:
    """RSI Wilder: lãi/lỗ trung bình đầu = SMA của ``period`` thay đổi, rồi làm mượt Wilder."""
    if period < 1:
        raise ValueError("period phải >= 1")
    out: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = values[i] - values[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    avg_g, avg_l = gains / period, losses / period

    def value(g: float, lo: float) -> float:
        if lo == 0:
            return 100.0 if g > 0 else 50.0
        return 100 - 100 / (1 + g / lo)

    out[period] = value(avg_g, avg_l)
    for i in range(period + 1, len(values)):
        d = values[i] - values[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
        out[i] = value(avg_g, avg_l)
    return out


def true_range(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]
) -> list[float]:
    """TR[0] = H−L; TR[i] = max(H−L, |H−C₋₁|, |L−C₋₁|)."""
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("highs, lows, closes phải cùng độ dài")
    out: list[float] = []
    for i, (h, lo) in enumerate(zip(highs, lows, strict=True)):
        if i == 0:
            out.append(h - lo)
        else:
            pc = closes[i - 1]
            out.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    return out


def atr(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14
) -> list[float | None]:
    """ATR Wilder: ATR đầu = SMA của ``period`` TR (từ TR[1]), sau đó (ATR₋₁·(n−1) + TR) / n.

    TR[0] không có close trước nên bỏ qua khi khởi tạo; giá trị đầu tiên nằm ở chỉ số ``period``.
    """
    if period < 1:
        raise ValueError("period phải >= 1")
    tr = true_range(highs, lows, closes)
    out: list[float | None] = [None] * len(tr)
    if len(tr) <= period:
        return out
    prev = sum(tr[1 : period + 1]) / period
    out[period] = prev
    for i in range(period + 1, len(tr)):
        prev = (prev * (period - 1) + tr[i]) / period
        out[i] = prev
    return out


def adx(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """ADX Wilder → ``(adx, +DI, −DI)``.

    - +DM = H − H₋₁ nếu lớn hơn L₋₁ − L và > 0, ngược lại 0; −DM đối xứng.
    - ±DI = 100 · ±DM / TR, cả ba làm mượt Wilder như ``atr``; giá trị đầu ở chỉ số ``period``.
    - DX = 100 · |+DI − −DI| / (+DI + −DI), tổng 0 → 0. ADX đầu = trung bình ``period`` DX đầu (chỉ
      số ``2·period − 1``), sau đó làm mượt Wilder.
    """
    trs = atr(highs, lows, closes, period)
    n = len(trs)
    up, down = [0.0] * n, [0.0] * n
    for i in range(1, n):
        u, d = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        up[i] = u if u > d and u > 0 else 0.0
        down[i] = d if d > u and d > 0 else 0.0
    out: list[float | None] = [None] * n
    plus, minus = list(out), list(out)
    if n <= period:
        return out, plus, minus
    p, m = sum(up[1 : period + 1]) / period, sum(down[1 : period + 1]) / period
    dx = []
    for i in range(period, n):
        if i > period:
            p = (p * (period - 1) + up[i]) / period
            m = (m * (period - 1) + down[i]) / period
        tr = trs[i]
        plus[i], minus[i] = (100 * p / tr, 100 * m / tr) if tr else (0.0, 0.0)
        dx.append(100 * abs(p - m) / (p + m) if p + m > 0 else 0.0)
    if len(dx) < period:
        return out, plus, minus
    prev = sum(dx[:period]) / period
    out[2 * period - 1] = prev
    for i in range(2 * period, n):
        prev = (prev * (period - 1) + dx[i - period]) / period
        out[i] = prev
    return out, plus, minus
