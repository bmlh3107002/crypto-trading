"""EXE-08: hai luật chỉ chạy bằng tiền giả và lịch luân phiên (DEC-88, DEC-89)."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from crypto_trading.common.enums import Side, SourceStatus
from crypto_trading.contracts.strategy import EntryProblem
from crypto_trading.strategy import breakout, day_range, h4, registry, reversal, rotation
from tests import rules_oracle as oracle
from tests.test_strategy import H4, MIN, SEC, N, T, bar, ending, quiet

LONG, SHORT = Side.LONG, Side.SHORT
NOW = T + 30 * SEC


def judge(rule, rows, now=None):
    return rule.evaluate(rows, symbol="BTCUSDT", now=now or rows[-1].close_time + 30 * SEC)


# --- reversal-1 ----------------------------------------------------------------------------------

FALL, RISE = ("90", "101", "89"), ("110.5", "111.5", "99")


def test_reversal_long_by_hand():
    # 20 giá đóng: 10 × 100, 9 × 100,5, 90. Trung bình 1994,5 / 20 = 99,725. Phương sai
    # (10 × 0,275² + 9 × 0,775² + 9,725²) / 20 = 5,036875 → lệch chuẩn 2,244298331.
    # ATR = (13 × 2 + 12) / 14 = 2,71428571.
    r = judge(reversal, ending(FALL))
    assert (r.strategy, r.signal, r.close, r.atr) == ("reversal-1", LONG, 90, D("2.71428571"))
    assert (r.channel_low, r.channel_high) == (D("95.23640334"), D("104.21359666"))
    assert r.input["middle"] == "99.72500000" and float(r.input["rsi"]) < 30
    p = r.proposal
    assert (p.side, p.stop, p.level, p.max_drift) == (
        LONG, D("84.57142858"), D("84.57142858"), D("1.357142855"))
    assert (p.bar_close, p.expires_at) == (T, T + 60 * MIN)
    assert reversal.exit_at(p.bar_close) == T + timedelta(days=5)


def test_reversal_short_by_hand():
    # Giá đóng nến trước 100,5; TR = 111,5 − 99 = 12,5 → ATR = (26 + 12,5) / 14 = 2,75.
    p = judge(reversal, ending(RISE)).proposal
    assert (p.side, p.close, p.stop, p.max_drift) == (SHORT, D("110.5"), D("116"), D("1.375"))


@pytest.mark.parametrize("last", [
    ("99.5", "101", "99"),  # trong dải
    ("100.2", "120", "80"),  # quét cả hai đầu rồi đóng vào trong
])
def test_reversal_needs_a_close_outside_the_band(last):
    r = judge(reversal, ending(last))
    assert (r.status, r.signal, r.proposal) == (SourceStatus.HEALTHY, None, None)


@pytest.mark.parametrize("last", ["96", "107"])
def test_reversal_needs_both_conditions(last):
    """Giá đóng đang nhảy 100 / 103 mỗi nến rồi ra ngoài dải: RSI vẫn quanh 45–65 thì không vào.

    Tính tay với 96: trung bình 2023 / 20 = 101,15, phương sai 70,55 / 20, dải dưới 97,39."""
    rows = [bar(i, "103" if i % 2 else "100", "104", "95") for i in range(N - 1)]
    rows.append(bar(N - 1, last, "108", "95"))
    r = judge(reversal, rows)
    assert not r.channel_low < r.close < r.channel_high and 30 < float(r.input["rsi"]) < 70
    assert last == "107" or r.channel_low.quantize(D("0.01")) == D("97.39")
    assert r.signal is None and oracle.reversal(rows) is None


@pytest.mark.parametrize(("last", "signal"), [("90", LONG), ("110", SHORT)])
def test_closing_exactly_on_the_band_is_not_outside(last, signal):
    """16 nến đóng ở 100 rồi 4 nến ở 90: trung bình 98, lệch chuẩn 4, dải dưới đúng bằng 90. Mới 3
    nến thì dải ở 91,36 (98,5 − 2 × 3,5707): có tín hiệu."""
    def rows(k):
        old = [bar(i, "100", "111", "89" if i % 2 else "88") for i in range(N - k)]
        return old + [bar(i, last, "111", "89" if i % 2 else "88") for i in range(N - k, N)]
    at, out = judge(reversal, rows(4)), judge(reversal, rows(3))
    assert at.close in (at.channel_low, at.channel_high) and at.signal is None
    assert not 30 <= float(at.input["rsi"]) <= 70
    assert out.signal is signal and oracle.reversal(rows(3)) == signal.value
    assert oracle.reversal(rows(4)) is None


def test_flat_prices_give_no_reversal():
    """Hai dải trùng nhau và trùng giá đóng, RSI không có lãi lỗ nào: không phải là ra ngoài dải."""
    rows = [bar(i, "100", "101" if i % 2 else "102") for i in range(N)]
    r = judge(reversal, rows)
    assert r.status is SourceStatus.HEALTHY and r.signal is None
    assert r.channel_low == r.channel_high == 100


# --- thoát của reversal-1 ------------------------------------------------------------------------

def closes(*values, end=T):
    n = len(values)
    return [bar(i, v, str(D(v) + 1), str(D(v) - 1), n=n, end=end, open=v)
            for i, v in enumerate(values)]


@pytest.mark.parametrize(("side", "last", "want"), [
    # 19 nến đóng ở 100; trung bình 20 = (1900 + x) / 20: x ≥ trung bình khi và chỉ khi x ≥ 100.
    (LONG, "99.99", False), (LONG, "100", True), (LONG, "101", True),
    (SHORT, "100.01", False), (SHORT, "100", True), (SHORT, "99", True)])
def test_reached_the_middle_by_hand(side, last, want):
    assert reversal.reached(side, closes(*["100"] * 19, last), T - H4) is want


def test_only_candles_closed_after_the_entry_count():
    rows = closes(*["100"] * 19, "101")
    assert reversal.reached(LONG, rows, T - SEC) and not reversal.reached(LONG, rows, T)


def test_a_candle_missed_while_the_bot_was_off_still_counts():
    """Nến giữa đã về trung bình, nến cuối lại rớt ra: vẫn là đáng lẽ đã thoát."""
    rows = closes(*["100"] * 19, "95", "101", "94", "93")
    assert reversal.reached(LONG, rows, rows[19].close_time)
    assert not reversal.reached(LONG, rows, rows[20].close_time)


def test_reached_skips_windows_with_a_missing_candle():
    rows = closes(*["100"] * 25, "101")
    assert reversal.reached(LONG, rows, T - H4)
    assert not reversal.reached(LONG, rows[:15] + rows[16:], T - H4)
    assert not reversal.reached(LONG, rows[-19:], T - H4)  # chưa đủ 20 nến
    assert not reversal.reached(LONG, [], T)


def test_look_back_covers_the_whole_holding_time():
    # Nến đầu tiên đóng sau lúc vào cần 19 nến trước nó; giữ tối đa 30 nến.
    assert reversal.LOOK_BACK == 50 and timedelta(days=5) / H4 == 30


# --- range-1 -------------------------------------------------------------------------------------

DAY = datetime(2026, 12, 22, tzinfo=UTC)


def day(*last, box=("100", "102", "98")):
    """Nến khung rồi các nến sau nó trong ngày 22/12; trước đó đi ngang."""
    end = DAY + (len(last) + 1) * H4
    rows = quiet(end=end)
    tail = [box, *last]
    return rows[:-len(tail)] + [bar(N - len(tail) + k, *x, end=end) for k, x in enumerate(tail)]


IN, IN2 = ("101", "103", "97"), ("100", "103", "97")  # râu ra ngoài, đóng bên trong


def test_range_long_by_hand():
    # Nến khung cao 102, thấp 98. ATR = (13 × (13 × 2 + 4) / 14 + 6) / 14 = 2,41836735.
    # Lệch tối đa: nửa ATR = 1,20918368 nhỏ hơn nửa khoảng SL = (103 − 98) / 2.
    r = judge(day_range, day(("103", "104", "98")))
    assert (r.strategy, r.signal, r.channel_high, r.channel_low) == ("range-1", LONG, 102, 98)
    p = r.proposal
    assert (p.level, p.stop, p.close, r.atr) == (102, 98, 103, D("2.41836735"))
    assert p.max_drift == D("1.209183675")
    assert p.bar_close == DAY + 2 * H4 and day_range.exit_at(p.bar_close) == DAY + 6 * H4


def test_range_short_by_hand():
    p = judge(day_range, day(IN, IN2, ("97", "101", "96"))).proposal
    assert (p.side, p.level, p.stop) == (SHORT, 98, 102) and p.bar_close.hour == 16


@pytest.mark.parametrize("before", range(5))
def test_every_candle_after_the_range_may_break_it_except_the_last(before):
    """Đóng lúc 8, 12, 16, 20 giờ UTC thì vào được; đóng lúc 0 giờ là đúng giờ thoát, không vào."""
    r = judge(day_range, day(*[IN, IN2, IN, IN2][:before], ("103", "104", "98")))
    assert (r.signal is LONG) is (before < 4)
    assert (r.channel_high, r.channel_low) == (102, 98)


def test_only_the_first_break_of_the_day():
    up, down = ("103", "104", "98"), ("97", "101", "96")
    assert judge(day_range, day(up, up)).signal is None
    assert judge(day_range, day(up, IN, down)).signal is None


@pytest.mark.parametrize("last", [("102", "104", "98"), ("98", "101", "96"), IN])
def test_touching_the_range_is_not_a_break(last):
    assert judge(day_range, day(last)).signal is None


@pytest.mark.parametrize("edge", ["102", "98"])
def test_closing_on_the_edge_does_not_use_up_the_day(edge):
    rows = day((edge, "103", "97"), ("103", "104", "98"))
    assert judge(day_range, rows).signal is LONG and oracle.day_range(rows) == ("LONG", 98)


def test_the_range_candle_itself_is_never_a_signal():
    r = judge(day_range, day(box=("150", "160", "90")))
    assert (r.signal, r.channel_high, r.channel_low) == (None, 160, 90)


def test_narrow_range_keeps_the_allowed_drift_inside_the_stop():
    """Khung hẹp 0,15 %: nửa ATR xa hơn cả SL, nên giá chỉ được chạy nửa khoảng SL."""
    p = judge(day_range, day(("100.2", "100.3", "100"), box=("100", "100.15", "100"))).proposal
    assert p.stop == 100 and p.max_drift == D("0.1")
    assert p.entry_problem(D("100.13"), p.created_at) is EntryProblem.BACK_INSIDE


@pytest.mark.parametrize("rule", [reversal, day_range, breakout])
def test_missing_candle_means_no_signal(rule):
    good = day(("103", "104", "98"))
    older = bar(0, "100.2", end=good[0].close_time, n=1)
    rows = [older, *good[:-2], good[-1]]  # vẫn đủ 500 nến, thiếu đúng nến khung 7–11 giờ sáng
    r = judge(rule, rows)
    assert (r.status, r.reasons) == (SourceStatus.INVALID, ("MISSING_CANDLES",))
    assert (r.signal, r.close) == (None, None)


@pytest.mark.parametrize("rule", [reversal, day_range])
def test_known_too_late_is_a_signal_without_a_proposal(rule):
    rows = ending(FALL)  # T là 12 giờ UTC: cũng là một lần phá khung (nến 90 dưới đáy 99)
    assert judge(rule, rows, T + 60 * MIN - SEC).proposal is not None
    late = judge(rule, rows, T + 60 * MIN)
    assert late.signal is not None and late.proposal is None


@pytest.mark.parametrize("rule", [reversal, day_range])
def test_no_candles_at_all(rule):
    r = rule.evaluate([], symbol="ETHUSDT", now=NOW)
    assert r.status is SourceStatus.MISSING and r.signal is None


# --- đối chiếu với chương trình viết riêng --------------------------------------------------------

def walk(seed, n, vol):
    rng, price, rows = random.Random(seed), 3000.0, []
    drift = 0.0
    for i in range(n):
        if i % 12 == 0:
            drift = rng.gauss(0, vol)
        o, price = price, price * (1 + drift / 2 + rng.gauss(0, vol))
        hi, lo = max(o, price) * (1 + rng.random() / 300), min(o, price) * (1 - rng.random() / 300)
        rows.append(bar(i, f"{price:.2f}", f"{hi + .01:.2f}", f"{lo - .01:.2f}", n=n,
                        open=f"{o:.2f}"))
    return rows


def test_both_rules_match_a_separate_program():
    n, rows = N + 420, walk(5, N + 420, 0.01)
    seen = {"reversal": {None: 0, "LONG": 0, "SHORT": 0}, "range": {None: 0, "LONG": 0, "SHORT": 0}}
    for end in range(N, n + 1):
        w = rows[end - N:end]
        # Trọng số của nến cũ hơn 300 nến dưới 10⁻⁹, bỏ đi cho nhanh.
        near, a = w[-320:], None
        r = judge(reversal, w)
        want = oracle.reversal(near)
        seen["reversal"][want] += 1
        assert (r.signal and r.signal.value) == want, w[-1]
        if want:
            a = float(oracle.atr(near))
            assert float(abs(r.proposal.stop - r.close)) == pytest.approx(2 * a, rel=1e-6)
            assert (r.proposal.stop < r.close) is (want == "LONG")
            assert float(r.proposal.max_drift) == pytest.approx(a / 2, rel=1e-6)
        r, want = judge(day_range, w), oracle.day_range(near)
        seen["range"][want and want[0]] += 1
        assert (r.signal and r.signal.value) == (want and want[0]), w[-1]
        if want:
            a = a or float(oracle.atr(near))
            gap = abs(float(r.close) - float(want[1]))
            assert r.proposal.stop == want[1]
            assert float(r.proposal.max_drift) == pytest.approx(min(a / 2, gap / 2), rel=1e-6)
    assert min(min(x.values()) for x in seen.values()) >= 8, seen


# --- lịch luân phiên ------------------------------------------------------------------------------

@pytest.mark.parametrize(("at", "want", "ends"), [
    ("2026-12-28T00:00", "range-1", "2027-01-04"),  # tuần đầu sau khi cài, còn đang lệnh tập
    ("2027-01-03T23:59", "range-1", "2027-01-04"),
    ("2027-01-04T00:00", "breakout-1", "2027-01-11"),  # 7 giờ sáng thứ Hai giờ VN
    ("2027-01-10T23:59", "breakout-1", "2027-01-11"),
    ("2027-01-11T00:00", "reversal-1", "2027-01-18"),
    ("2027-01-18T00:00", "range-1", "2027-01-25"),
    ("2027-01-25T00:00", "breakout-1", "2027-02-01")])
def test_weeks_by_hand(at, want, ends):
    at = datetime.fromisoformat(at).replace(tzinfo=UTC)
    assert rotation.turn(at) == want
    assert rotation.ends(at) == datetime.fromisoformat(ends).replace(tzinfo=UTC)


def test_weeks_match_a_separate_program():
    for i in range(-400, 1200):
        d = date(2027, 1, 4) + timedelta(days=i)
        at = datetime(d.year, d.month, d.day, 23, 59, tzinfo=UTC)
        assert rotation.turn(at) == oracle.turn(d), d
        assert at < rotation.ends(at) <= at + rotation.WEEK and rotation.ends(at).weekday() == 0


def test_exit_times_by_hand():
    at = datetime(2027, 1, 20, 20, tzinfo=UTC)
    assert rotation.exit_at("breakout-1", at) is None
    assert rotation.exit_at("reversal-1", at) == datetime(2027, 1, 25, 20, tzinfo=UTC)
    assert [rotation.exit_at("range-1", at.replace(hour=h)) for h in (8, 12, 16, 20)] == [
        datetime(2027, 1, 21, tzinfo=UTC)] * 4


def test_numbers_are_the_ones_the_user_approved():  # thiết kế 32
    r, d = reversal, day_range
    assert (r.BAND_BARS, r.BAND_SD, r.RSI_BARS, r.RSI_LOW, r.RSI_HIGH, r.STOP_ATR, r.DRIFT_ATR,
            r.HOLD) == (20, 2, 14, 30, 70, 2, D("0.5"), timedelta(days=5))
    assert (d.LAST, d.DRIFT_ATR, d.DRIFT_STOP) == (4, D("0.5"), D("0.5"))
    assert rotation.ORDER == ("breakout-1", "reversal-1", "range-1")
    assert h4.VALID_FOR == timedelta(hours=1) and h4.WINDOW == 500


def test_each_rule_has_its_own_job():
    """Chung một loại job thì lỗi của luật này bị lần chạy tốt của luật kia che mất."""
    assert len(set(registry.JOBS.values())) == len(registry.JOBS) == 3
    assert registry.JOBS["breakout-1"] == "STRATEGY"  # nhật ký cũ vẫn chạy lại được
