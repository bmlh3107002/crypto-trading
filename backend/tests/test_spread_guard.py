"""FAST-03 (case 2-C38, 2-C39): chênh lệch giãn — trung vị 10 giây, giữ 60 giây."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from crypto_trading.ingestion.spread_guard import SpreadGuard, WideSpread

T0 = datetime(2026, 12, 23, 13, 30, tzinfo=UTC)
NARROW, WIDE = "0.02", "1"


def t(s: float) -> datetime:
    return T0 + timedelta(seconds=s)


def feed(g, start, bps, seconds):
    """2 báo giá / giây trong ``[start, start + seconds)``, như luồng thật."""
    for i in range(int(seconds * 2)):
        g.add(t(start + i / 2), Decimal(bps))


def guard(bps=NARROW, seconds=20):
    g = SpreadGuard()
    feed(g, 0, bps, seconds)
    return g


def test_nothing_seen_yet():
    assert SpreadGuard().read(T0) is None


@pytest.mark.parametrize("bps,blocked", [("0.999999", False), ("1", True), ("58.5", True)])
def test_threshold(bps, blocked):
    assert guard(bps).read(t(20)) == (WideSpread(None) if blocked else None)


def test_short_spike_does_not_block_but_half_the_window_does():
    g = guard()
    feed(g, 20, "73", 4.5)  # 9 trên 20 mẫu
    assert g.read(t(24.5)) is None
    g.add(t(24.5), Decimal("73"))  # 10 trên 20: số giữa lớn hơn đã vượt
    assert g.read(t(24.5)) == WideSpread(None)


def test_window_is_exactly_ten_seconds():
    g = SpreadGuard()
    g.add(t(0), Decimal(WIDE))
    g.add(t(0.5), Decimal(NARROW))
    g.add(t(0.6), Decimal(NARROW))
    g.add(t(9.9), Decimal(WIDE))   # 2 giãn / 2 hẹp → giãn
    assert g.read(t(9.9)) == WideSpread(None)
    g.add(t(10), Decimal(NARROW))  # mẫu ở đúng 10 giây trước đã ra khỏi cửa sổ: 1 / 3
    assert g.read(t(10)) == WideSpread(t(69.9))


def test_opens_after_sixty_quiet_seconds_and_a_new_episode_restarts():
    g = guard(WIDE)
    last = 19.5
    feed(g, 20, NARROW, 30)  # 5 giây đầu trung vị vẫn còn giãn
    end = g.read(t(49.5)).until
    assert t(last) + timedelta(seconds=60) < end <= t(last + 5) + timedelta(seconds=60)
    feed(g, 50, WIDE, 10)
    assert g.read(t(59.5)) == WideSpread(None)
    feed(g, 60, NARROW, 64)
    until = g.read(t(123.5)).until
    assert until > end and g.read(until - timedelta(milliseconds=1)) == WideSpread(until)
    assert g.read(until) is None
    feed(g, 124, NARROW, 10)
    assert g.read(t(100)) is None  # đã hết hẳn, không chỉ hết theo giờ máy


def test_lost_price_while_held_restarts_the_count():
    g = guard(WIDE)
    feed(g, 20, NARROW, 20)
    g.add(t(300), Decimal(NARROW))  # 260 giây không biết gì
    g.add(t(300.5), Decimal(NARROW))
    assert g.read(t(300.5)) == WideSpread(t(360))


def test_ten_second_gap_is_not_a_loss():
    g = SpreadGuard()
    g.add(t(0), Decimal(WIDE))
    g.add(t(10), Decimal(NARROW))
    assert g.read(t(10)) == WideSpread(t(60))


def test_lost_price_without_an_episode_changes_nothing():
    g = guard()
    g.add(t(300), Decimal(NARROW))
    assert g.read(t(300)) is None
