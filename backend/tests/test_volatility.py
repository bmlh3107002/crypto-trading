"""FAST-04 (case 2-C13 … 2-C15): biên độ 15 phút từ nến 5 phút."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from binance_gateway.errors import GatewayError

from crypto_trading.common.enums import SourceStatus
from crypto_trading.common.time import from_epoch_ms, to_epoch_ms
from crypto_trading.ingestion import volatility as V
from crypto_trading.ingestion.volatility import Bar, Burst, VolatilityFeed, last_burst, parse_bars

BTC = "BTCUSDT"
OK, STALE, MISSING = SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING
M5, MIN, SEC = timedelta(minutes=5), timedelta(minutes=1), timedelta(seconds=1)
T = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)
PCT = Decimal("0.015")
# Dòng thật từ fapi.binance.com, lấy 2026-12-22.
REAL = [1797919800000, "44811.60", "44870.50", "44755.00", "44870.40", "909.076", 1797920099999,
        "40748893.53510", 19227, "564.497", "25306134.31310", "0"]


class Exchange:
    """Nến theo giờ ``now``; ``prices[open_time] = (cao, thấp)``, còn lại đứng ở 100."""

    def __init__(self):
        self.now, self.prices, self.edit, self.calls = T, {}, lambda r: r, []

    def klines(self, symbol, interval, *, start_ms, end_ms, limit):
        self.calls.append((symbol, interval, start_ms, end_ms, limit))
        out = []
        for ms in range(start_ms, end_ms + 1, 300_000):
            h, lo = self.prices.get(from_epoch_ms(ms), ("100", "100"))
            out.append([ms, "100", h, lo, "100", "1", ms + 299_999])
        return self.edit(out)


@pytest.fixture
def x():
    return Exchange()


@pytest.fixture
def feed(x):
    return VolatilityFeed(x, (BTC,), clock=lambda: x.now)


def look(x, feed, now):
    x.now = now + timedelta(microseconds=123)  # giờ máy thật luôn lẻ
    feed.run_due()
    return feed.read(BTC)


def test_chosen_thresholds():
    assert V.THRESHOLDS == {"BTCUSDT": Decimal("0.015"), "ETHUSDT": Decimal("0.02")}
    assert (V.HOLD, V.WINDOW * V.BAR) == (30 * MIN, 15 * MIN)
    with pytest.raises(KeyError):  # cặp chưa đo thì không có ngưỡng để đoán
        VolatilityFeed(Exchange(), ("SOLUSDT",))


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


def test_block_starts_within_the_running_bar_and_ends_30_min_after_last_burst(x, feed):
    spike = T + 10 * MIN
    assert look(x, feed, spike + SEC) == (None, OK)
    x.prices[spike] = ("102", "100")
    assert look(x, feed, spike + 20 * SEC) == (Burst(None), OK)  # nến còn chạy
    # Nến giật nằm trong cửa sổ của 2 nến sau; cửa sổ cuối đóng lúc spike + 15 phút.
    end = spike + 15 * MIN + 30 * MIN
    assert look(x, feed, spike + 15 * MIN - SEC) == (Burst(None), OK)
    assert look(x, feed, spike + 15 * MIN) == (Burst(end), OK)
    assert look(x, feed, end - SEC) == (Burst(end), OK)
    assert look(x, feed, end) == (None, OK)


def test_new_burst_extends(x, feed):
    x.prices[T] = ("102", "100")
    x.prices[T + 30 * MIN] = ("100", "98")
    assert look(x, feed, T + 46 * MIN) == (Burst(T + 75 * MIN), OK)


def test_restart_still_remembers_the_burst(x):
    x.prices[T] = ("102", "100")
    x.now = T + 44 * MIN + 59 * SEC
    fresh = VolatilityFeed(x, (BTC,), clock=lambda: x.now)
    assert fresh.read(BTC) == (None, MISSING)
    fresh.run_due()
    assert fresh.read(BTC) == (Burst(T + 45 * MIN), OK)


def test_request_covers_the_hold(x, feed):
    look(x, feed, T + 7 * MIN)
    assert x.calls == [(BTC, "5m", to_epoch_ms(T - 40 * MIN), to_epoch_ms(T + 7 * MIN), 10)]


def test_same_error_is_logged_once(x, feed, caplog):
    x.edit = lambda r: []
    for i in range(3):
        look(x, feed, T + i * 15 * SEC)
    assert [r.error for r in caplog.records] == ["BAR_COUNT"]


def test_error_keeps_last_answer_for_60_seconds_only(x, feed, caplog):
    x.prices[T] = ("102", "100")
    assert look(x, feed, T + 16 * MIN)[0] == Burst(T + 45 * MIN)

    def boom(_):
        raise GatewayError("TIMEOUT")
    x.edit = boom
    assert look(x, feed, T + 17 * MIN) == (Burst(T + 45 * MIN), OK)
    assert look(x, feed, T + 17 * MIN + SEC) == (None, STALE)
    assert [r.error for r in caplog.records if r.name == "crypto_trading.volatility"] == ["TIMEOUT"]
    x.edit = lambda r: r
    assert look(x, feed, T + 18 * MIN) == (Burst(T + 45 * MIN), OK)
    x.now -= 5 * SEC  # đồng hồ lùi
    assert feed.read(BTC) == (None, STALE)


def test_unexpected_error_is_logged_without_its_message(x, feed, caplog):
    def boom(_):
        raise ValueError("https://SECRET")
    x.edit = boom
    assert look(x, feed, T) == (None, MISSING)
    assert "SECRET" not in str([vars(r) for r in caplog.records])


def test_one_pair_failing_does_not_stop_the_other(x):
    feed = VolatilityFeed(x, ("BTCUSDT", "ETHUSDT"), clock=lambda: x.now)
    x.edit = lambda r: r if x.calls[-1][0] == "ETHUSDT" else []
    assert feed.run_due() == 1
    assert feed.read("BTCUSDT")[1] is MISSING and feed.read("ETHUSDT") == (None, OK)


def at(i, col, value):
    def edit(rows):
        rows[i][col] = value
        return rows
    return edit


@pytest.mark.parametrize("edit", [
    lambda r: r[1:], lambda r: r[:-2], lambda r: r[:4] + r[5:], lambda r: [],
    lambda r: r + [r[-1]], lambda r: r[:-1] + [r[-2]], lambda r: r[::-1],
    at(3, 2, 101.0), at(3, 2, "NaN"), at(3, 3, "0"), at(3, 3, "-1"), at(3, 2, "99"),
    at(3, 3, "101"), at(3, 6, 1), at(3, 0, None), at(3, 0, "x"),
    lambda r: r[:3] + [None] + r[4:], lambda r: r[:3] + [[1]] + r[4:]])
def test_holes_and_bad_rows_are_unknown(x, feed, edit):
    x.edit = edit
    assert look(x, feed, T + 7 * MIN) == (None, MISSING)


def test_new_bar_not_on_the_exchange_yet_is_fine(x, feed):
    x.edit = lambda r: r[:-1]
    x.prices[T] = ("102", "100")
    assert look(x, feed, T + 5 * MIN) == (Burst(T + 35 * MIN), OK)


def test_real_row():
    start = from_epoch_ms(REAL[0])
    rows = [[r := REAL[0] + i * 300_000, *REAL[1:6], r + 299_999, *REAL[7:]] for i in range(10)]
    got = parse_bars(rows, start)
    assert got[0] == Bar(start, Decimal("44870.50"), Decimal("44755.00")) and len(got) == 10


def test_thread_starts_reads_and_stops(x):
    import threading
    import time
    closed = []
    feed = VolatilityFeed(x, (BTC,), clock=lambda: x.now, close=lambda: closed.append(1))
    feed.start()
    feed.start()
    for _ in range(100):
        if x.calls:
            break
        time.sleep(0.02)
    feed.stop()
    assert len(x.calls) == 1 and closed == [1]
    assert not any(t.name == "ct-volatility" for t in threading.enumerate())
