"""BTE-09: bán đồng vừa bị báo gỡ (``delist-1``). Mọi giá ở đây là giả."""

import csv
import hashlib
import json
import random
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from math import inf, nan
from pathlib import Path
from statistics import fmean, stdev

import pytest

from crypto_trading.backtest import delist, delist_run
from crypto_trading.backtest.data import DataError, load_bars, minute_of, time_of
from crypto_trading.backtest.delist import (
    BASE,
    DAY,
    DOUBLED,
    HOUR,
    Bars,
    Event,
    Rule,
    Trade,
    by_batch,
    nearest,
    short,
    verdict,
)

SCRIPTS = Path(__file__).parents[1] / "scripts"
LISTS = Path(__file__).parents[2] / "docs" / "ket-qua" / "delist-1"
D0 = minute_of(datetime(2025, 3, 10, tzinfo=UTC))  # ngày vào
IN, OUT = D0 + 5, D0 + 2 * DAY + 7 * HOUR
E = Event("AUSDT", D0 - DAY + 500, IN, OUT, False)


def flat(price=100.0, days=3, step=1, start=D0) -> Bars:
    n = days * DAY // step
    return Bars(start, step, [price] * n, [price] * n, [price] * n, [2] * n)


def put(b: Bars, minute: int, *, open=None, high=None, close=None, state=None) -> None:
    i = (minute - b.start) // b.step
    if open is not None:
        b.open[i] = open
    if close is not None:
        b.close[i] = close
    b.high[i] = max(b.high[i], b.open[i], b.close[i]) if high is None else high
    if state is not None:
        b.state[i] = state


def hole(b: Bars, first: int, last: int) -> None:
    for m in range(first, last, b.step):
        i = (m - b.start) // b.step
        b.open[i], b.high[i], b.close[i], b.state[i] = nan, -inf, nan, 0


def rates(value=0.0, every=8, days=3, start=D0) -> dict[int, float]:
    return {h: value for h in range(start // HOUR, (start + days * DAY) // HOUR, every)}


def go(b=None, r=None, rule=BASE, event=E) -> Trade:
    got = short(event, event.symbol, b or flat(), rates() if r is None else r, rule)
    assert isinstance(got, Trade), got
    return got


# --- số tính tay ---------------------------------------------------------------------------------


def test_numbers_are_those_of_the_approved_text():
    assert (delist.FEE, BASE.slip, BASE.stop_slip, BASE.stop) == (0.0005, 0.003, 0.01, 0.40)
    assert (DOUBLED.slip, DOUBLED.stop_slip, DOUBLED.stop) == (0.006, 0.02, 0.40)
    assert (delist.RISK, delist.CONTROLS, delist.VOLUME_DAYS, delist.QUIET_DAYS) == (
        0.02, 10, 30, 30)
    assert (delist.MIN_TRADES, delist.MIN_BATCHES, delist.MIN_YEARLY) == (60, 24, 0.05)
    assert (delist.MAX_BATCH_LOSS, delist.MAX_DRAWDOWN, delist.RESAMPLES) == (0.03, 0.30, 100_000)
    assert [time_of(x).date().isoformat() for x in (delist.RECENT, delist.END)] == [
        "2025-01-01", "2026-12-01"]
    assert [(k, r.stop, r.early) for k, r in delist.VARIANTS.items()] == [
        ("sl_25", 0.25, 0), ("sl_60", 0.60, 0), ("ra_som_1_ngay", 0.40, DAY)]


def test_flat_price_loses_only_costs():
    t = go()
    # Bán 100 → 99,7; mua lại 100 → 100,3; phí 0,05 % trên 99,7 và trên 100,3.
    assert (t.opened, t.closed, t.stopped) == (IN, OUT, False)
    assert (t.entry, t.exit) == (pytest.approx(99.7), pytest.approx(100.3))
    assert t.net == pytest.approx((99.7 - 100.3 - 0.0005 * (99.7 + 100.3)) / 99.7)


def test_falling_price_by_hand():
    b = flat()
    for m in range(OUT, OUT + HOUR):
        put(b, m, open=50.0, close=50.0, high=50.0)
    t = go(b)
    assert t.exit == pytest.approx(50.15)
    assert t.net == pytest.approx((99.7 - 50.15 - 0.0005 * 149.85) / 99.7)


def test_stop_by_hand_and_batch_risk_is_two_percent():
    b = flat()
    level = 99.7 * 1.4
    put(b, D0 + 700, high=level - 1e-6)
    put(b, D0 + 900, high=level + 1e-6)
    t = go(b)
    assert (t.closed, t.stopped) == (D0 + 900, True)
    assert t.exit == pytest.approx(level * 1.01)
    assert t.net == pytest.approx(1 - 1.414 - 0.0005 * 2.414)
    assert t.net * delist.weight() == pytest.approx(-0.02)
    assert delist.weight() == pytest.approx(0.0482, abs=1e-4)


def test_stop_is_checked_from_the_entry_minute_on():
    b = flat()
    put(b, IN, high=200.0)
    assert go(b).closed == IN and go(b).stopped
    b = flat()
    put(b, IN - 1, high=200.0)  # trước lúc vào: không liên quan
    assert not go(b).stopped


def test_gap_over_the_stop_fills_at_the_open():
    b = flat()
    put(b, D0 + 900, open=250.0, high=260.0, close=240.0)
    t = go(b)
    assert t.stopped and t.exit == pytest.approx(252.5)
    assert t.net * delist.weight() < -0.03  # nhảy qua SL thì lỗ hơn mức dự tính


def test_funding_received_and_paid_by_hand():
    # Sáu kỳ sau lúc vào: 08, 16 / 00, 08, 16 / 00 giờ (07:00 ngày thứ ba đã ra). Kỳ 00:00 ngày đầu
    # ở trước lúc vào nên không tính.
    t = go(r=rates(0.001))
    assert t.funding == pytest.approx(6 * 0.001 * 100 / 99.7)
    assert go(r=rates(-0.001)).funding == pytest.approx(-t.funding)
    assert t.net - go().net == pytest.approx(t.funding)


def test_funding_uses_the_price_at_that_moment():
    b = flat()
    put(b, D0 + 480, open=80.0)
    r = rates()
    r[(D0 + 480) // HOUR] = -0.01
    assert go(b, r).funding == pytest.approx(-0.01 * 80 / 99.7)
    hole(b, D0 + 470, D0 + 490)  # phút đó thiếu: lấy giá đóng gần nhất trước đó
    put(b, D0 + 469, close=90.0)
    assert go(b, r).funding == pytest.approx(-0.01 * 90 / 99.7)


def test_paid_funding_tightens_the_stop_at_once():
    r = rates()
    r[(D0 + 480) // HOUR] = -0.10
    paid = 0.10 * 100 / 99.7
    level = 99.7 * (1.4 - paid)
    b = flat()
    put(b, D0 + 479, high=level + 1)  # trước kỳ thu: SL cũ
    put(b, D0 + 480, high=level + 1e-6)
    t = go(b, r)
    assert (t.closed, t.stopped) == (D0 + 480, True)
    assert t.exit == pytest.approx(level * 1.01)
    # Lỗ giá + funding vẫn đúng 40 % trước trượt giá và phí.
    assert level / 99.7 - 1 - t.funding == pytest.approx(0.40)


def test_received_funding_never_loosens_the_stop():
    b = flat()
    put(b, D0 + 900, high=99.7 * 1.4 + 1e-6)
    assert go(b, rates(0.02)).stopped
    # Trả rồi nhận lại: SL giữ ở mức đã siết.
    r = rates()
    r[(D0 + 480) // HOUR], r[(D0 + 960) // HOUR] = -0.10, 0.10
    b = flat()
    put(b, D0 + 1000, high=99.7 * 1.31)
    assert go(b, r).stopped


def test_huge_funding_closes_the_trade_by_itself():
    r = rates()
    r[(D0 + 480) // HOUR] = -0.45
    t = go(r=r)
    assert (t.closed, t.stopped) == (D0 + 480, True) and t.exit == pytest.approx(101.0)


def test_exit_minute_uses_the_open_and_the_stop_only_if_already_crossed():
    b = flat()
    put(b, OUT, high=500.0)  # giá vọt sau khi đã ra ở giá mở
    assert not go(b).stopped
    put(b, OUT, open=150.0, high=500.0)
    assert go(b).stopped and go(b).exit == pytest.approx(151.5)
    b = flat()
    put(b, OUT - 1, high=500.0)
    assert go(b).closed == OUT - 1


def test_funding_due_at_the_exit_minute_is_counted():
    e = Event("AUSDT", E.announced, IN, D0 + 2 * DAY + 8 * HOUR, False)
    assert go(r=rates(-0.001), event=e).funding == pytest.approx(-7 * 0.001 * 100 / 99.7)


def test_nothing_after_the_exit_matters():
    b, c = flat(), flat()
    for m in range(OUT + 1, D0 + 3 * DAY):
        put(c, m, open=900.0, high=900.0, close=900.0)
    assert go(b) == go(c)
    r = rates()
    assert go(r=r | {h: 0.5 for h in r if h * HOUR > OUT}) == go(r=r)


def test_early_exit_variant():
    assert go(rule=Rule(early=DAY)).closed == OUT - DAY


# --- dữ liệu xấu ---------------------------------------------------------------------------------


def test_waits_up_to_an_hour_for_the_first_trade():
    b = flat()
    for m in range(IN, IN + 59):
        put(b, m, state=1)
    put(b, IN + 59, open=70.0)
    t = go(b)
    assert t.opened == IN + 59 and t.entry == pytest.approx(70 * 0.997)
    put(b, IN + 59, state=1)
    assert short(E, "AUSDT", b, rates()) == "KHÔNG VÀO ĐƯỢC"


def test_frozen_candles_after_the_contract_closed_are_not_an_exit():
    b = flat()
    for m in range(OUT - 30, D0 + 3 * DAY):  # kho vẫn ghi nến đứng yên, không có giao dịch
        put(b, m, high=900.0, state=1)
    assert short(E, "AUSDT", b, rates()) == "KHÔNG RA ĐƯỢC"
    put(b, OUT + 59, open=40.0, high=40.0, state=2)
    t = go(b)
    assert (t.closed, t.exit) == (OUT + 59, pytest.approx(40.12))


def test_missing_minutes():
    b = flat()
    hole(b, D0 + 900, D0 + 960)  # đúng 60 phút: chấp nhận
    assert not go(b).stopped
    hole(b, D0 + 960, D0 + 961)
    assert short(E, "AUSDT", b, rates()) == "THIẾU NẾN"
    b = flat()
    hole(b, IN, IN + 10)
    assert go(b).opened == IN + 10


def test_separate_holes_do_not_add_up():
    b = flat()
    hole(b, D0 + 900, D0 + 940)
    hole(b, D0 + 941, D0 + 981)
    assert not go(b).stopped


def test_funding_at_the_very_minute_of_a_late_entry_is_not_ours():
    b = flat()
    for m in range(IN, D0 + 60):
        put(b, m, state=1)
    t = go(b, rates(0.001, every=1))
    assert t.opened == D0 + 60  # vào đúng 01:00: kỳ 01:00 thuộc người giữ trước đó
    assert t.funding == pytest.approx((OUT // HOUR - D0 // HOUR - 1) * 0.001 * 100 / 99.7)


def test_missing_funding():
    r = rates()
    del r[(D0 + 960) // HOUR]
    assert short(E, "AUSDT", flat(), r) == "THIẾU FUNDING"
    r = rates()
    for h in [h for h in r if h * HOUR >= OUT - 8 * HOUR]:  # hai kỳ cuối
        del r[h]
    assert short(E, "AUSDT", flat(), r) == "THIẾU FUNDING"
    assert short(E, "AUSDT", flat(), {}) == "THIẾU FUNDING"


def test_events_outside_the_data_are_refused():
    assert short(E, "AUSDT", flat(days=2), rates()) == "NGOÀI DỮ LIỆU"
    assert short(E, "AUSDT", flat(start=D0 + DAY), rates()) == "NGOÀI DỮ LIỆU"
    b = flat()
    cut = OUT - D0 + 59  # thiếu một phút trong quãng chờ ra
    assert short(E, "AUSDT", Bars(D0, 1, b.open[:cut], b.high[:cut], b.close[:cut], b.state[:cut]),
                 rates()) == "NGOÀI DỮ LIỆU"
    e = Event("AUSDT", E.announced, IN, IN + DAY, False)
    assert short(e, "AUSDT", flat(), rates(), Rule(early=DAY)) == "NGOÀI DỮ LIỆU"


def test_hourly_bars_for_the_control_group():
    b = flat(step=HOUR)
    t = go(b, rates(0.001))
    # Vào ở giá mở nến 00:00, ghi giờ vào 00:05 nên không nhận funding 00:00.
    assert (t.opened, t.closed) == (IN, OUT) and t.funding == pytest.approx(
        6 * 0.001 * 100 / 99.7)
    put(b, D0 + 900, high=141.0)
    assert go(b).closed == D0 + 900 and go(b).stopped
    b = flat(step=HOUR)
    hole(b, D0 + 600, D0 + 660)
    assert not go(b).stopped
    hole(b, D0 + 660, D0 + 720)
    assert short(E, "AUSDT", b, rates()) == "THIẾU NẾN"
    b = flat(step=HOUR)
    put(b, D0, state=1)
    assert short(E, "AUSDT", b, rates()) == "KHÔNG VÀO ĐƯỢC"


# --- nhóm so sánh --------------------------------------------------------------------------------


def volumes(**total) -> dict[str, dict[int, float]]:
    return {s: {d: v / 30 for d in range(100, 140)} for s, v in total.items()}


def test_nearest_by_ratio_of_turnover():
    many = {f"N{i:02d}": 100.0 * 1.5 ** (i + 1) for i in range(9)}
    v = volumes(T=100.0, HALF=50.0, FAR=1.0, **many)
    got = nearest("T", 130, v, {})
    assert got[:3] == ["N00", "HALF", "N01"]  # 1,5 lần; 2 lần; 2,25 lần
    assert len(got) == 10 and "FAR" not in got and "T" not in got


def test_nearest_looks_only_at_the_thirty_days_before():
    v = volumes(T=100.0, **{f"N{i:02d}": 100.0 + i for i in range(12)})
    base = nearest("T", 130, v, {})
    assert base == [f"N{i:02d}" for i in range(10)]
    v["N00"][130] = 1e12  # chính ngày báo và về sau: không dùng
    v["N00"][99] = 1e12
    assert nearest("T", 130, v, {}) == base
    v["N00"][100] = 0.0
    del v["N01"][129]
    assert nearest("T", 130, v, {}) == [f"N{i:02d}" for i in range(2, 12)]


def test_nearest_skips_coins_with_a_notice_within_thirty_days():
    v = volumes(T=100.0, **{f"N{i:02d}": 100.0 + i for i in range(14)})
    notices = {f"N0{i}": [d * DAY + 5] for i, d in enumerate((100, 99, 160, 161))}
    got = nearest("T", 130, v, notices)
    assert "N00" not in got and "N02" not in got and {"N01", "N03"} <= set(got)


def test_nearest_refuses_to_guess():
    with pytest.raises(ValueError, match="chỉ có 9"):
        nearest("T", 130, volumes(T=1.0, **{f"N{i}": 1.0 for i in range(9)}), {})
    v = volumes(T=1.0, **{f"N{i:02d}": 1.0 for i in range(10)})
    v["T"][110] = 0.0
    with pytest.raises(ValueError, match="không đủ 30 ngày"):
        nearest("T", 130, v, {})


# --- thống kê và bảy điều kiện -------------------------------------------------------------------


def deal(day: int, net: float, coin="A", symbol=None, year=2025) -> Trade:
    a = minute_of(datetime(year, 1, 1, tzinfo=UTC)) + day * DAY
    e = Event(coin, a, a + DAY + 5, a + 5 * DAY, False)
    return Trade(e, symbol or coin, e.enter, e.leave, 1.0, 1.0, False, 0.0, net)


def test_batch_mean_is_the_mean_of_coins_not_of_trades():
    ts = [deal(0, 0.10, "A"), deal(0, 0.30, "B"), deal(9, -0.2, "A")]
    assert list(by_batch(ts).values()) == [pytest.approx(0.2), -0.2]
    assert list(by_batch([deal(9, 0.5), deal(0, 0.1)]).values()) == [0.1, 0.5]  # theo thời gian
    cs = [deal(0, 0.1, "A", "X"), deal(0, 0.3, "A", "Y"), deal(0, 0.6, "B", "X")]
    assert list(by_batch(cs).values()) == [pytest.approx(0.4)]


def test_t_quantile_matches_the_printed_table():
    for p, df, x in ((0.995, 25, 2.787), (0.975, 25, 2.060), (0.995, 23, 2.807), (0.975, 1, 12.706),
                     (0.95, 10, 1.812), (0.995, 120, 2.617)):
        assert delist.t_quantile(p, df) == pytest.approx(x, abs=6e-4)


def test_lower_bound_is_the_smaller_of_two(monkeypatch):
    monkeypatch.setattr(delist, "RESAMPLES", 20_000)
    rng = random.Random(1)
    xs = [rng.gauss(0.1, 0.2) for _ in range(26)]
    got = delist.lower_bound(xs, 0.99)
    assert got["t"] == pytest.approx(fmean(xs) - 2.787 * stdev(xs) / 26**0.5, abs=1e-4)
    assert got["bootstrap"] == pytest.approx(fmean(xs) - 2.576 * stdev(xs) / 26**0.5, abs=0.02)
    assert got["low"] == min(got["t"], got["bootstrap"])
    assert delist.lower_bound(xs, 0.95)["low"] > got["low"]
    assert delist.lower_bound(xs, 0.99) == got
    skew = [-0.4] * 3 + [0.1] * 23  # vài lần lỗ to: hai cách khác nhau, lấy cận thấp hơn
    got = delist.lower_bound(skew, 0.99)
    assert got["bootstrap"] != got["t"] and got["low"] == min(got["bootstrap"], got["t"])


def test_drawdown_by_hand():
    assert delist.drawdown([0.1, -0.1, -0.1, 0.5]) == pytest.approx(1 - 0.81)
    assert delist.drawdown([-0.2]) == pytest.approx(0.2) and delist.drawdown([0.1]) == 0


def test_without_best_by_hand():
    ts = [deal(9 * i, x) for i, x in enumerate([0.5, 0.4, 0.1, -0.1, 0.0])]
    # Bỏ hai đợt tốt nhất; và bỏ riêng một lệnh tốt nhất.
    assert delist.without_best(ts) == (pytest.approx(0.0), pytest.approx(0.1))
    pair = [deal(0, 0.9, "A"), deal(0, -0.9, "B"), deal(9, 0.5), deal(18, 0.1)]
    # Bỏ A thì đợt đầu còn −0,9: trung bình ba đợt là −0,1. Bỏ lệnh nào khác cũng cao hơn.
    assert delist.without_best(pair)[1] == pytest.approx(-0.1)
    assert delist.without_best([deal(0, 0.5)]) == (0.0, 0.0)


def sample(net=0.25, noise=0.05, batches=26, coins=3, year=2025):
    rng = random.Random(5)
    return [deal(9 * d, net + rng.gauss(0, noise), c, year=year)
            for d in range(batches) for c in "ABCDEF"[:coins]]


def failed(ts, doubled=None, controls=None) -> list[str]:
    zero = [Trade(t.event, "X", t.opened, t.closed, 1.0, 1.0, False, 0.0, 0.0) for t in ts]
    v = verdict(ts, ts if doubled is None else doubled, zero if controls is None else controls)
    assert v["passed"] == all(v["checks"].values()) and (v["result"] == "ĐẠT") == v["passed"]
    return [k for k, ok in v["checks"].items() if not ok]


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(delist, "RESAMPLES", 4000)


def test_each_condition_can_fail_alone(quick):
    good = sample()
    assert failed(good) == []
    assert failed(sample(batches=23)) == ["1_data"] and failed(sample(batches=24)) == []
    assert failed(sample(coins=2, batches=29)) == ["1_data"]  # 58 lệnh
    assert failed(sample(coins=2, batches=30)) == []  # đúng 60
    # Hai đợt lỗ nặng giữa nhiều đợt lãi: trung bình cao nhưng cận dưới 99 % chạm dưới 0.
    wild = [deal(9 * d, (0.62 if d % 2 else -0.35) + 0.01 * i, "ABC"[i]) for d in range(26)
            for i in range(3)]
    lower = [Trade(t.event, "X", 0, 0, 1, 1, False, 0.0, t.net - 0.2) for t in wild]
    assert failed(wild, controls=lower) == ["2_ci99"]
    same = [Trade(t.event, "X", t.opened, t.closed, 1, 1, False, 0.0, t.net) for t in good]
    assert failed(good, controls=same) == ["3_controls_ci95"]
    assert failed(sample(year=2022)) == ["4_recent"]
    assert failed(good, doubled=[deal(0, -0.001)]) == ["6_double_slip"]
    crash = [*good[3:], *(deal(0, -0.65, c) for c in "ABC")]
    assert failed(crash) == ["7_losses"]


def test_two_lucky_batches_are_not_enough(quick):
    ts = [deal(9 * d, 3.0 if d in (3, 20) else -0.01, c) for d in range(26) for c in "ABC"]
    v = verdict(ts, ts, ts)
    assert v["mean"] > 0 and not v["checks"]["5_without_best"]
    assert v["without_two_best_batches"] == pytest.approx(-0.01)


def test_one_lucky_coin_is_not_enough(quick):
    ts = [*sample(coins=2, batches=30), deal(900, 9.0, "A"), deal(900, -8.9, "B")]
    v = verdict(ts, ts, ts)
    assert v["without_two_best_batches"] > 0 > v["without_best_trade"]
    assert not v["checks"]["5_without_best"]


def test_recent_yearly_by_hand(quick):
    ts = sample(noise=0.0, net=0.2)
    early = [deal(9 * i, 5.0, c, year=2023) for i in range(3) for c in "ABC"]
    v = verdict(ts + early, ts, [Trade(t.event, "X", 0, 0, 1, 1, False, 0, 0) for t in ts + early])
    assert v["recent_yearly"] == pytest.approx(26 * 0.2 * delist.weight() * 365 / 699)
    # Mức 5 %/năm ứng với khoảng 11 % mỗi đợt khi có 18 đợt, như văn bản đã nói.
    assert 0.05 * 699 / 365 / 18 / delist.weight() == pytest.approx(0.11, abs=0.002)


def test_drawdown_alone_can_fail(quick):
    # Bảy mươi đợt lỗ nhẹ hơn 3 % vốn mỗi đợt, liền nhau, giữa rất nhiều đợt lãi.
    ts = [deal(3 * d, -0.5 if d < 16 else 0.3, c) for d in range(120) for c in "AB"]
    v = verdict(ts, ts, [Trade(t.event, "X", 0, 0, 1, 1, False, 0, 0) for t in ts])
    assert v["worst_batch_on_capital"] > -0.03 and v["drawdown"] > 0.30
    assert not v["checks"]["7_losses"]


def test_missing_controls_or_no_trades_is_a_failure(quick):
    ts = sample()
    assert verdict(ts, ts, [t for t in ts if t.event.batch != ts[0].event.batch])["result"] == (
        "KHÔNG ĐẠT, thiếu dữ liệu")
    assert not verdict([], [], [])["passed"]
    bad = [*ts[1:], deal(0, nan)]
    with pytest.raises(ValueError, match="không phải số"):
        verdict(bad, bad, ts)


# --- đọc danh sách, file -------------------------------------------------------------------------


def test_locked_lists_match_the_approved_text():
    for name, want in delist_run.LOCKED.items():
        assert hashlib.sha256((LISTS / name).read_bytes()).hexdigest() == want
    es = delist_run.read_events(LISTS / "su-kien.csv")
    assert (len(es), len({e.batch for e in es}), sum(e.by_spot for e in es)) == (68, 26, 14)
    recent = {e.batch for e in es if e.enter >= delist.RECENT}
    assert len(recent) == 18 and max(e.leave for e in es) < delist.END
    assert not {"HEIUSDT", "MOVRUSDT", "PNUTUSDT"} & {e.symbol for e in es}
    notices = delist_run.read_notices(LISTS / "bao-go.csv")
    assert all(e.announced in notices[e.symbol] for e in es)


HEAD = "hop_dong,bao_utc,hop_dong_dong_utc,spot_dong_utc,vao_utc,ra_utc,nguon_gio_dong"


def listing(tmp_path, *lines) -> Path:
    p = tmp_path / "su-kien.csv"
    p.write_text("\n".join([HEAD, *lines]) + "\n")
    return p


def test_event_times_are_recomputed(tmp_path):
    good = "AUSDT,2025-03-09 08:20,2025-03-14 09:00,2025-03-20 03:00,2025-03-10 00:05,{},x"
    (e,) = delist_run.read_events(listing(tmp_path, good.format("2025-03-14 07:00")))
    assert (e.enter, time_of(e.leave).hour, e.by_spot) == (IN, 7, False)
    with pytest.raises(DataError, match="không đúng luật"):
        delist_run.read_events(listing(tmp_path, good.format("2025-03-14 08:00")))
    spot = "AUSDT,2025-03-09 08:20,{},2025-03-13 03:00,2025-03-10 00:05,2025-03-13 01:00,x"
    for contract in ("", "2025-03-14 09:00"):
        (e,) = delist_run.read_events(listing(tmp_path, spot.format(contract)))
        assert e.by_spot
    short_ = "AUSDT,2025-03-09 08:20,2025-03-11 02:00,2025-03-13 03:00,2025-03-10 00:05,{},x"
    with pytest.raises(DataError, match="không đúng luật"):  # còn dưới 24 giờ
        delist_run.read_events(listing(tmp_path, short_.format("2025-03-11 00:00")))


def test_overlapping_or_repeated_events_are_refused(tmp_path):
    a = ("AUSDT,2025-03-09 08:20,2025-03-14 09:00,2025-03-20 03:00,"
         "2025-03-10 00:05,2025-03-14 07:00,x")
    b = ("BUSDT,2025-03-13 08:20,2025-03-18 09:00,2025-03-20 03:00,"
         "2025-03-14 00:05,2025-03-18 07:00,x")
    with pytest.raises(DataError, match="chồng"):
        delist_run.read_events(listing(tmp_path, a, b))
    with pytest.raises(DataError, match="trùng"):
        delist_run.read_events(listing(tmp_path, a, a))


def test_months():
    m = [minute_of(datetime(*x, tzinfo=UTC)) for x in ((2025, 11, 30, 23), (2026, 1, 1))]
    assert delist_run.months(*m) == ["2025-11", "2025-12", "2026-01"]
    assert delist_run.months(m[0], m[0]) == ["2025-11"]


def zipped(path: Path, lines) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(path.stem + ".csv", "\n".join(lines) + "\n")
    return path


def line(minute, o, h, lo, c, vol=1.0, quote=1.0) -> str:
    return f"{minute * 60_000},{o!r},{h!r},{lo!r},{c!r},{vol!r},0,{quote!r},1,0,0,0"


def test_load_bars(tmp_path):
    p = tmp_path / "AUSDT-1h-2025-03.zip"
    m = minute_of(datetime(2025, 3, 1, tzinfo=UTC))
    good = line(m, 2.0, 3.0, 1.0, 2.5, quote=7.0)
    assert load_bars(zipped(p, ["open_time,open", good]), "AUSDT", "1h") == {
        m: (2.0, 3.0, 1.0, 2.5, 7.0)}
    for bad in ([good, good], [line(m + 1, 2.0, 3.0, 1.0, 2.5)], [line(m - 60, 2.0, 3.0, 1.0, 2.5)],
                [line(m, 2.0, 1.5, 1.0, 1.2)], [line(m, 2.0, 3.0, 0.0, 2.5)], ["1,2,3"],
                [line(m, 2.0, 3.0, 1.0, 3.5)], [line(m, 2.0, 3.0, 1.0, 0.5)],
                [line(m, 2.0, 3.0, 1.0, 2.5, quote=-1.0)], [line(m, nan, 3.0, 1.0, 2.5)]):
        with pytest.raises(DataError):
            load_bars(zipped(p, bad), "AUSDT", "1h")
    with pytest.raises(DataError):
        load_bars(zipped(p, [good]), "BUSDT", "1h")


def test_read_hours_keeps_gaps_and_silent_hours(tmp_path):
    m = minute_of(datetime(2025, 3, 1, tzinfo=UTC))
    zipped(tmp_path / "AUSDT-1h-2025-03.zip", [
        line(m, 2.0, 3.0, 1.0, 2.5), line(m + 120, 4.0, 6.0, 3.0, 5.0, 0.0, 0.0)])
    b = delist_run.read_hours([tmp_path / "AUSDT-1h-2025-03.zip"], "AUSDT")
    assert (b.start, b.step, len(b.state)) == (m, 60, 31 * 24)
    assert list(b.state[:4]) == [2, 0, 1, 0]
    assert (b.open[0], b.high[0], b.close[0]) == (2.0, 3.0, 2.5) and b.close[2] == 5.0
    assert b.open[1] != b.open[1] and b.high[1] == -inf


def test_controls_need_a_spot_market_that_month_but_the_target_does_not():
    day = E.batch
    v = {s: {d: 1.0 + i for d in range(day - 40, day + 5)}
         for i, s in enumerate(["AUSDT", *(f"N{k:02d}" for k in range(12))])}
    spot = {f"N{k:02d}": {"2025-03"} for k in range(12)} | {"N00": {"2025-02"}}
    (got,) = delist_run.choose([E], v, {}, spot)
    assert got == [f"N{k:02d}" for k in range(1, 11)]


# --- trọn đường: tải → chạy → đối chiếu ----------------------------------------------------------

T0 = datetime(2025, 1, 10, tzinfo=UTC)


class World:
    """Kho giả: vài đồng bị gỡ, nhiều đồng thường, giá ngẫu nhiên nhưng tất định."""

    def __init__(self, folder: Path, *, drift: float, batches=26, coins=3, other=0.0) -> None:
        self.files: dict[str, bytes] = {}
        self.funding, self.lists = folder / "funding", folder / "lists"
        self.funding.mkdir(parents=True)
        self.lists.mkdir()
        rng, self.tmp = random.Random(11), folder
        gone = [(f"G{b:02d}{'ABC'[i]}USDT", T0 + timedelta(days=24 * b)) for b in range(batches)
                for i in range(coins)]
        rows, marks = [HEAD], ["bao_utc,hop_dong"]
        f = "%Y-%m-%d %H:%M"
        spans: dict[str, tuple[datetime, datetime]] = {}
        for n, (s, day) in enumerate(gone):
            told = day + timedelta(hours=8, minutes=20)
            spot = day + timedelta(days=4, hours=3)
            close = day + timedelta(days=3, hours=9) if n % 4 else day + timedelta(days=9)
            leave = min(close, spot) - timedelta(hours=2)
            rows.append(",".join([s, told.strftime(f), close.strftime(f), spot.strftime(f),
                                  (day + timedelta(days=1, minutes=5)).strftime(f),
                                  leave.strftime(f), "gia"]))
            marks.append(f"{told.strftime(f)},{s}")
            spans[s] = (day - timedelta(days=35), leave + timedelta(hours=3))
            self.minutes(s, day, leave, drift, rng)
        (self.lists / "su-kien.csv").write_text("\n".join(rows) + "\n")
        (self.lists / "bao-go.csv").write_text("\n".join(marks) + "\n")
        last = gone[-1][1] + timedelta(days=10)
        normal = [f"N{i:02d}USDT" for i in range(14)]
        spans |= {s: (T0 - timedelta(days=40), last) for s in normal}
        book = {}
        for s, (a, b) in spans.items():
            size = rng.uniform(1e5, 1e6)
            days = [a + timedelta(days=k) for k in range((b - a).days + 1)]
            self.monthly(s, "1d", {d: line(minute_of(d), 1.0, 1.0, 1.0, 1.0, 1.0,
                                           size * rng.uniform(0.5, 1.5)) for d in days})
            if s in normal:
                self.hours(s, a, b, other, rng)
            months = self.pay(s, a, b, rng)
            book[s] = {"spot": s, "funding": months, "spot_months": months}
        (self.funding / "danh-muc.json").write_text(json.dumps({"coins": book}))

    def add(self, key: str, lines) -> None:
        p = zipped(self.tmp / "x.zip", lines)
        self.files[key], self.files[key + ".CHECKSUM"] = p.read_bytes(), (
            hashlib.sha256(p.read_bytes()).hexdigest() + "  x\n").encode()

    def monthly(self, s, interval, lines) -> None:
        groups: dict[str, list[str]] = {}
        for t, x in lines.items():
            groups.setdefault(f"{t:%Y-%m}", []).append(x)
        for m, g in groups.items():
            self.add(f"data/futures/um/monthly/klines/{s}/{interval}/{s}-{interval}-{m}.zip", g)

    def minutes(self, s, day, leave, drift, rng) -> None:
        price, d = 10.0, day + timedelta(days=1)
        while d <= leave:
            out = []
            for k in range(DAY):
                o, price = price, price * (1 + drift / DAY + rng.gauss(0, 0.0025))
                if rng.random() < 0.01:
                    continue  # phút thiếu
                top = max(o, price) * (1 + abs(rng.gauss(0, 0.002)))
                out.append(line(minute_of(d) + k, o, top, min(o, price) * 0.999, price,
                                0.0 if rng.random() < 0.05 else 1.0))
            self.add(f"data/futures/um/daily/klines/{s}/1m/{s}-1m-{d:%Y-%m-%d}.zip", out)
            d += timedelta(days=1)

    def hours(self, s, a, b, drift, rng) -> None:
        price, out = 5.0, {}
        for k in range(int((b - a) / timedelta(hours=1))):
            t = a + timedelta(hours=k)
            o, price = price, price * (1 + drift / 24 + rng.gauss(0, 0.012))
            out[t] = line(minute_of(t), o, max(o, price) * 1.004, min(o, price) * 0.99, price)
        self.monthly(s, "1h", out)

    def pay(self, s, a, b, rng) -> list[str]:
        groups: dict[str, list[str]] = {}
        t = a
        while t <= b:
            x = rng.gauss(-0.001, 0.004) if rng.random() < 0.97 else -0.15
            groups.setdefault(f"{t:%Y-%m}", []).append(
                f"{int(t.timestamp() * 1000) + rng.randrange(20)},8,{x:.8f}")
            t += timedelta(hours=8)
        for m, g in groups.items():
            zipped(self.funding / f"{s}-fundingRate-{m}.zip", g)
        return sorted(groups)

    def fetch(self, url: str) -> bytes:
        if "?" not in url:
            return self.files[url.split("data.binance.vision/")[1]]
        prefix = url.split("prefix=")[1].replace("%2F", "/")
        return "".join(f"<Key>{k}</Key>" for k in self.files if k.startswith(prefix)).encode()


@pytest.fixture
def fetcher():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import fetch_delist
        yield fetch_delist
    finally:
        sys.path.remove(str(SCRIPTS))


def run_world(w: World, fetcher, out: Path, capsys) -> dict:
    where = ["--funding", str(w.funding), "--lists", str(w.lists)]
    data = w.tmp / "data"
    assert fetcher.main([str(data), *where], w.fetch) == 0
    assert delist_run.main([str(data), *where, "--out", str(out), "--draft"]) == 0
    capsys.readouterr()
    return json.loads((out / "tong-hop.json").read_text())


def cross_check(w: World, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / "check_delist.py"),
                           str(w.tmp / "data"), str(w.funding), str(w.lists), str(out)],
                          capture_output=True, text=True, check=False)


def test_whole_path_random_prices_fail_and_the_separate_program_agrees(
        tmp_path, fetcher, capsys, monkeypatch):
    monkeypatch.setattr(delist, "RESAMPLES", 40_000)
    w = World(tmp_path / "w", drift=0.0)
    got = run_world(w, fetcher, tmp_path / "out", capsys)
    v = got["verdict"]
    assert v["result"] == "KHÔNG ĐẠT" and v["trades"] == 78 and got["commit"] == "draft"
    assert got["report_only"]["all"]["stopped"] >= 1 and not got["data"]["missing"]
    p = cross_check(w, tmp_path / "out")
    assert p.returncode == 0 and p.stdout.rstrip().endswith("KHỚP"), p.stdout + p.stderr
    # Sửa một con số là bị phát hiện.
    rows = list(csv.reader((tmp_path / "out" / "lenh.csv").open(newline="")))
    rows[5][-1] = repr(float(rows[5][-1]) + 1e-6)
    with (tmp_path / "out" / "lenh.csv").open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)
    assert cross_check(w, tmp_path / "out").returncode == 1


def test_small_sample_is_reported_as_missing_data_and_bad_input_stops(
        tmp_path, fetcher, capsys, monkeypatch):
    w = World(tmp_path / "w", drift=0.0, batches=2)
    w.add("data/futures/um/monthly/klines/N00USDT/1d/N00USDT-1d-2025-06.zip", ["không cần tới"])
    got = run_world(w, fetcher, tmp_path / "out", capsys)
    assert got["verdict"]["result"] == "KHÔNG ĐẠT, thiếu dữ liệu" and got["verdict"]["trades"] == 6
    assert not list((w.tmp / "data").glob("*2025-06*"))  # chỉ tải đúng tháng cần
    p = cross_check(w, tmp_path / "out")
    assert p.returncode == 0 and "thiếu dữ liệu: KHỚP" in p.stdout, p.stdout + p.stderr
    # Không ghi đè; danh sách khác bản khóa thì không chạy chính thức.
    where = [str(w.tmp / "data"), "--funding", str(w.funding), "--lists", str(w.lists)]
    with pytest.raises(SystemExit, match="không ghi đè"):
        delist_run.main([*where, "--out", str(tmp_path / "out"), "--draft"])
    monkeypatch.setattr(delist_run, "code_commit", lambda draft: "abc")
    with pytest.raises(SystemExit, match="đã khóa"):
        delist_run.main([*where, "--out", str(tmp_path / "out2")])
    # Thư mục dữ liệu lệch danh mục, hoặc danh mục ghi nhóm so sánh khác → dừng.
    book = w.tmp / "data" / "danh-muc.json"
    text = json.loads(book.read_text())
    text["controls"][0].reverse()
    book.write_text(json.dumps(text))
    with pytest.raises(DataError, match="không trùng"):
        delist_run.main([*where, "--out", str(tmp_path / "out2"), "--draft"])
    (w.tmp / "data" / "thua.zip").write_bytes(b"")
    with pytest.raises(DataError, match="lệch danh mục"):
        delist_run.main([*where, "--out", str(tmp_path / "out2"), "--draft"])


def test_a_trade_that_cannot_be_computed_also_drops_its_controls(tmp_path, fetcher, capsys):
    w = World(tmp_path / "w", drift=0.0, batches=1)
    key = next(k for k in w.files if "/G00AUSDT/1m/" in k and k.endswith(".zip"))
    day = w.files[key]
    (tmp_path / "in.zip").write_bytes(day)
    with zipfile.ZipFile(tmp_path / "in.zip") as z:
        lines = z.read(z.namelist()[0]).decode().split()
    w.add(key, [",".join([*x.split(",")[:5], "0.0", *x.split(",")[6:]]) for x in lines])
    got = run_world(w, fetcher, tmp_path / "out", capsys)
    assert got["verdict"]["trades"] == 2
    assert got["data"]["missing"]["base: KHÔNG VÀO ĐƯỢC"] == ["G00AUSDT 2025-01-11"]
    with (tmp_path / "out" / "so-sanh.csv").open(newline="") as f:
        assert {r["dong_bi_go"] for r in csv.DictReader(f)} == {"G00BUSDT", "G00CUSDT"}
    p = cross_check(w, tmp_path / "out")
    assert p.returncode == 0, p.stdout + p.stderr


def test_whole_path_steady_fall_passes(tmp_path, fetcher, capsys, monkeypatch):
    monkeypatch.setattr(delist, "RESAMPLES", 40_000)
    w = World(tmp_path / "w", drift=-0.20)
    # Một đồng so sánh mất file nến giờ, một mất funding: bỏ riêng đồng đó, có ghi lại.
    for k in [k for k in w.files if "/N03USDT/1h/" in k]:
        del w.files[k]
    for p in w.funding.glob("N05USDT-*.zip"):
        p.unlink()
    got = run_world(w, fetcher, tmp_path / "out", capsys)
    assert got["verdict"]["result"] == "ĐẠT", got["verdict"]
    (reason, lost), = got["data"]["missing"].items()
    assert reason == "so sánh: KHÔNG CÓ FILE" and {x.split()[0] for x in lost} == {
        "N03USDT", "N05USDT"}
    p = cross_check(w, tmp_path / "out")
    assert p.returncode == 0, p.stdout + p.stderr


def test_fetch_refuses_a_wrong_checksum_and_builds_the_right_paths(tmp_path, fetcher):
    assert fetcher.key("1000XUSDT-1m-2025-04-09.zip") == (
        "data/futures/um/daily/klines/1000XUSDT/1m/1000XUSDT-1m-2025-04-09.zip")
    assert fetcher.key("AUSDT-1h-2025-04.zip") == (
        "data/futures/um/monthly/klines/AUSDT/1h/AUSDT-1h-2025-04.zip")
    with pytest.raises(ValueError):
        fetcher.key("AUSDT-5m-2025-04.zip")
    body = b"abc"
    good = hashlib.sha256(body).hexdigest().encode()
    name = "AUSDT-1h-2025-04.zip"
    with pytest.raises(RuntimeError, match="sai mã"):
        fetcher.download(lambda u: b"0 x" if u.endswith("CHECKSUM") else body, tmp_path, name)
    assert not (tmp_path / name).exists()
    calls = []

    def fetch(u):
        calls.append(u)
        return good + b"  x" if u.endswith("CHECKSUM") else body
    assert fetcher.download(fetch, tmp_path, name) == 3
    assert fetcher.download(fetch, tmp_path, name) == 3
    assert sum(not u.endswith("CHECKSUM") for u in calls) == 1  # đã đúng mã thì không tải lại
