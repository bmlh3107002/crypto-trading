"""Luật giá chạy mạnh DEC-24, chỉ còn cho bài kiểm lại chiến lược v1 (DEC-53)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from crypto_trading.backtest import volatility as V
from crypto_trading.backtest.volatility import Bar, last_burst

M5, MIN = timedelta(minutes=5), timedelta(minutes=1)
T = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)
PCT = Decimal("0.015")


def test_numbers_of_the_published_v1_run_are_frozen():
    assert V.THRESHOLDS == {"BTCUSDT": Decimal("0.015"), "ETHUSDT": Decimal("0.02")}
    assert (V.HOLD, V.WINDOW * V.BAR, V.COUNT) == (30 * MIN, 15 * MIN, 10)


def bars(*hl):
    return [Bar(T + i * M5, Decimal(h), Decimal(lo)) for i, (h, lo) in enumerate(hl)]


def test_range_uses_three_bars_hand_checked():
    # 101,5 / 100 = 1,5 % khi hai đầu cách nhau 2 nến; cách 3 nến (20 phút) thì không.
    flat = ("100.5", "100.5")
    assert last_burst(bars(("101", "100"), flat, ("101.5", "101")), PCT) == T + 3 * M5
    assert last_burst(bars(("101", "100"), flat, flat, ("101.5", "101")), PCT) is None
    assert last_burst(bars(("101.5", "101"), flat, ("101", "100")), PCT) == T + 3 * M5  # rơi
    assert last_burst(bars(("101.4999", "100"), flat, flat), PCT) is None
    # Mẫu số là giá thấp: 98,5 → 100 là 1,5228 %, không phải 1,5 % của giá cao.
    assert last_burst(bars(("100", "98.53"), flat, flat), Decimal("0.0149")) is not None
    assert last_burst(bars(("101.5", "100"), flat), PCT) is None  # chưa đủ 15 phút
