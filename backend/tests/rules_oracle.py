"""Chương trình đối chiếu cho ``reversal-1``, ``range-1`` và lịch luân phiên, viết riêng từ văn bản
người dùng duyệt (thiết kế 32). Không gọi hàm nào của hệ thống.

Cố ý đi đường khác: tính bằng phân số; dải Bollinger so bằng bình phương nên không cần căn; RSI viết
thành tổng có trọng số thay vì cộng dồn; khung ngày tra theo giờ ghi trên nến; lịch đếm từng ngày.
"""

from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction as F


def _wilder(xs: list[F], n: int = 14) -> F:
    """Trung bình ``n`` số đầu có trọng số (1−1/n)^m; mỗi số sau: 1/n × (1−1/n)^(số nến từ nó)."""
    keep, rest = 1 - F(1, n), xs[n:]
    m = len(rest)
    return sum(xs[:n], F(0)) / n * keep ** m + sum(
        (x * keep ** (m - 1 - i) for i, x in enumerate(rest)), F(0)) / n


def atr(rows) -> F:
    h, lo, c = ([F(getattr(r, k)) for r in rows] for k in ("high", "low", "close"))
    return _wilder([max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1]))
                    for i in range(1, len(rows))])


def reversal(rows) -> str | None:
    c = [F(r.close) for r in rows]
    last = c[-20:]
    n, total = len(last), sum(last)
    # |close − mid| > 2 × sd  ⟺  (n·close − tổng)² > 4 × (n·Σx² − tổng²)
    gap = n * c[-1] - total
    out = gap * gap > 4 * (n * sum(x * x for x in last) - total * total)
    moves = [b - a for a, b in zip(c, c[1:], strict=False)]
    up, down = _wilder([max(m, F(0)) for m in moves]), _wilder([max(-m, F(0)) for m in moves])
    if out and gap < 0 and up * 70 < down * 30:  # RSI < 30
        return "LONG"
    if out and gap > 0 and up * 30 > down * 70:  # RSI > 70
        return "SHORT"
    return None


def day_range(rows) -> tuple[str, F] | None:
    """(chiều, SL) nếu nến cuối là nến đầu tiên trong ngày đóng ngoài khung 00–04 giờ UTC."""
    last = rows[-1]
    today = {r.open_time.hour: r for r in rows if r.open_time.date() == last.open_time.date()}
    if last.open_time.hour not in (4, 8, 12, 16):
        return None
    top, bottom = F(today[0].high), F(today[0].low)
    outside = [h for h in sorted(today) if h > 0
               and (F(today[h].close) > top or F(today[h].close) < bottom)]
    if outside[:1] != [last.open_time.hour]:
        return None
    return ("LONG", bottom) if F(last.close) > top else ("SHORT", top)


def turn(day: date) -> str:
    """Đếm từng ngày từ thứ Hai 04/01/2027, đổi luật mỗi khi gặp thứ Hai."""
    names, at, i = ["breakout-1", "reversal-1", "range-1"], date(2027, 1, 4), 0
    while at < day:
        at += timedelta(days=1)
        i += at.weekday() == 0
    while at > day:
        i -= at.weekday() == 0
        at -= timedelta(days=1)
    return names[i % 3]
