"""BTE-10: theo xu hướng trên 20 đồng (``trend-1``). Mọi giá ở đây là giả."""

import csv
import hashlib
import json
import math
import random
import subprocess
import sys
import urllib.parse
import zipfile
from dataclasses import replace
from datetime import date
from math import inf, nan
from pathlib import Path
from statistics import fmean, stdev

import pytest

from crypto_trading.backtest import delist, trend, trend_run
from crypto_trading.backtest.data import MISSING, QUIET, TRADED, DataError
from crypto_trading.backtest.trend import (
    BASE,
    DOUBLED,
    HOLD,
    WINDOWS,
    Daily,
    Market,
    Month,
    Result,
    Rule,
    Track,
    day_of,
    positions,
    simulate,
)

SCRIPTS = Path(__file__).parents[1] / "scripts"
CONTRACTS = Path(__file__).parents[2] / "docs" / "ket-qua" / "trend-1" / "hop-dong.csv"
D0 = day_of(date(2025, 6, 1))
UP, DOWN, OUT = (1,) * 9, (-1,) * 9, (0,) * 9
SD = 0.02
FULL = 0.25 / (SD * math.sqrt(365)) / 20  # cỡ đủ của một đồng dao động 2 % mỗi ngày
STOP = 0.08
UNIT = STOP + 1.08 * 0.0055 + 0.0015
IN = 0.0015  # phí và trượt giá mỗi lần khớp


def approx(x):
    return pytest.approx(x, rel=1e-9, abs=1e-13)


def coin(symbol="AUSDT", opens=(100.0,) * 4, closes=None, signals=UP, sd=SD, more=1):
    """Đồng giả từ ngày trước ``D0``; tín hiệu và độ dao động đặt sẵn, không tính từ giá.
    ``more`` ngày sau cuối vẫn còn giao dịch."""
    opens = [opens[0], *opens, *[opens[-1]] * more]
    closes = [opens[0], *(closes or opens[1:len(opens) - more]), *[opens[-1]] * more]
    n = len(opens)
    b = Daily(symbol, D0 - 1, opens, [max(x) for x in zip(opens, closes, strict=True)],
              [min(x) for x in zip(opens, closes, strict=True)], closes, [1e9] * n, [TRADED] * n)
    signals = [signals] * n if isinstance(signals[0], int) else [*signals]
    signals += [signals[-1]] * (n - len(signals))
    sds = [sd] * n if isinstance(sd, float) else [*sd, *[sd[-1]] * (n - len(sd))]
    return Track(b, {D0 - 1 + i: i for i in range(n)}, signals, sds)


def market(*tracks, days=4, months=None, funding=None):
    names = tuple(t.bars.symbol for t in tracks)
    return Market({t.bars.symbol: t for t in tracks},
                  months or [Month(D0, D0 + days, names, ())],
                  {n: (funding or {}).get(n, {}) for n in names})


# --- số trong luật -------------------------------------------------------------------------------


def test_numbers_are_those_of_the_approved_text():
    assert (5, 10, 20, 30, 60, 90, 150, 250, 360) == WINDOWS
    assert BASE == Rule(20, 0.02, 4.0, 0.001, 0.005, True, False, False, WINDOWS)
    assert DOUBLED == replace(BASE, slip=0.002, stop_slip=0.01)
    assert HOLD == replace(BASE, hold=True)
    assert (trend.FEE, trend.VOL_TARGET, trend.MAX_SIZE, trend.VOL_DAYS) == (0.0005, 0.25, 2.0, 90)
    assert (trend.YEAR**2, trend.MAX_STOP, trend.BAND) == (approx(365), 0.60, 0.20)
    assert (trend.AGE, trend.VOLUME_DAYS, trend.MIN_VOLUME) == (365, 30, 2_000_000)
    assert [trend.date_of(x).isoformat() for x in (trend.START, trend.RECENT, trend.END)] == [
        "2021-04-01", "2025-04-01", "2026-12-01"]
    assert (trend.MIN_MONTHS, trend.MAX_DROPPED, trend.MIN_YEARLY) == (68, 0.01, 0.05)
    assert (trend.MAX_DAY_LOSS, trend.MAX_WEEK_LOSS, trend.MAX_DRAWDOWN) == (0.05, 0.10, 0.20)
    assert (trend.SHIFTS, trend.MIN_SHIFT, trend.MAX_SHIFT) == (1000, 180, 1800)
    assert trend.FUNDING_GAP == 8 and len(trend.month_starts()) == 69
    assert trend.VARIANTS["tran_5"].cap == 0.05 and trend.VARIANTS["10_dong"].coins == 10
    assert trend.VARIANTS["khung_5"].windows == (5,) and len(trend.VARIANTS) == 13
    got = trend.shifts()
    assert len(got) == 1000 and min(got) >= 180 and max(got) <= 1800 and len(set(got)) > 700


def test_locked_list_is_the_file_in_the_repo():
    assert hashlib.sha256(CONTRACTS.read_bytes()).hexdigest() == trend_run.LOCKED
    got = trend_run.read_contracts(CONTRACTS)
    assert len(got) == 609 and sum(map(len, got.values())) == 21_988
    assert not {"BTCDOMUSDT", "DEFIUSDT", "ALLUSDT", "FOOTBALLUSDT", "BLUEBIRDUSDT", "USDCUSDT",
                "PAXGUSDT"} & set(got)
    assert trend_run.between("2021-11", "2022-02") == ["2021-11", "2021-12", "2022-01", "2022-02"]


# --- tín hiệu ------------------------------------------------------------------------------------


def test_channel_by_hand():
    #        đủ 3 ngày: đỉnh 12 → mua, chặn (10+12)/2 = 11
    closes = [10, 11, 12, 11.5, 13, 12, 11.75, 11, 10, 10.5, 10.75, 10.25, 9]
    #  ngày 3: 11,5 > 11, giữ; giữa (11..12) = 11,5 → chặn 11,5
    #  ngày 4: đỉnh mới; giữa (11,5..13) = 12,25 → chặn 12,25
    #  ngày 5: 12 ≤ 12,25 → ra. ngày 6: đáy của (13; 12; 11,75) → bán, chặn 12,375
    #  ngày 7, 8: đáy mới, chặn xuống 11,5 rồi 10,875; ngày 9: 10,5 chưa chạm, giữa 10,5
    #  ngày 10: đỉnh của (10; 10,5; 10,75) → mua, chặn 10,375; ngày 11: đáy của ba ngày → bán
    assert positions(closes, 3) == [0, 0, 1, 1, 1, 0, -1, -1, -1, -1, 1, -1, -1]


def test_touching_the_guard_exactly_leaves_and_the_guard_never_loosens():
    # Mua ở 12, chặn 11; về đúng 11 thì ra, dù 11 không phải đáy của khung.
    assert positions([10, 11, 12, 11], 4) == [0, 0, 0, 0]
    assert positions([10, 10.5, 11, 12, 11], 4) == [0, 0, 0, 1, 0]
    # Bán ở 10, chặn 11; về đúng 11 thì ra.
    assert positions([12, 11.5, 11, 10, 11], 4) == [0, 0, 0, -1, 0]
    # Chặn đã lên 14 thì không lùi về điểm giữa thấp hơn của khung sau.
    up = [10, 12, 14, 16, 15.5, 15, 14.75, 14.5, 14.9]
    assert positions(up, 4)[3:7] == [1, 1, 1, -1]
    assert positions([20, 18, 16, 14, 14.5, 15, 15.25], 4)[3:] == [-1, -1, -1, 1]


def test_guard_trails_with_the_middle_of_the_window():
    closes = [10, 11, 12, 13, 14, 15, 14, 13.4, 13.6]
    # khung 5: mua từ ngày 4 (chặn 12), ngày 5 chặn 13, ngày 6 chặn 13,5 → ngày 7 ra ở 13,4
    assert positions(closes, 5) == [0, 0, 0, 0, 1, 1, 1, 0, 0]
    closes = [20, 19, 18, 17, 16, 15, 16, 16.6, 16.4]
    assert positions(closes, 5) == [0, 0, 0, 0, -1, -1, -1, 0, 0]


def test_guard_stays_when_an_old_peak_leaves_the_window():
    # Khung 4: đỉnh 16 làm chặn lên 14,9; khi 16 ra khỏi khung, điểm giữa chỉ còn 14,4.
    closes = [10, 10.1, 10.2, 16, 14, 13.8, 13.9, 15, 14.5]
    assert positions(closes, 4) == [0, 0, 0, 1, 1, 1, 1, 1, 0]
    assert positions([30 - c for c in closes], 4) == [0, 0, 0, -1, -1, -1, -1, -1, 0]


def test_flat_prices_give_no_signal():
    assert positions([5.0] * 10, 3) == [0] * 10


def daily(closes, start=D0 - 500, symbol="AUSDT", quote=5e6, state=None):
    n = len(closes)
    return Daily(symbol, start, closes, closes, closes, closes,
                 [quote] * n if isinstance(quote, float) else quote, state or [TRADED] * n)


def test_track_needs_a_full_year_and_uses_ninety_moves():
    rng = random.Random(1)
    closes = [100.0]
    for _ in range(399):
        closes.append(closes[-1] * math.exp(rng.gauss(0, 0.03)))
    t = trend.track(daily(closes))
    assert min(t.where) == D0 - 500 + 364 and max(t.where) == D0 - 500 + 399
    assert len(t.signals) == len(t.sigma) == 36 == len(t.where)
    moves = [closes[i] / closes[i - 1] - 1 for i in range(1, 400)]
    assert t.sigma[-1] == approx(stdev(moves[-90:])) and t.sigma[0] == approx(stdev(moves[274:364]))
    for j, n in enumerate(WINDOWS):
        assert [s[j] for s in t.signals] == positions(closes, n)[364:]
    assert not trend.track(daily(closes[:364])).where
    assert list(trend.track(daily(closes[:365])).where) == [D0 - 500 + 364]


def test_a_reused_name_starts_again_from_zero():
    state = [TRADED] * 370 + [QUIET] * 3 + [TRADED] * 366 + [MISSING] + [TRADED] * 10
    b = daily([100.0 + i % 7 for i in range(len(state))], state=state)
    assert trend.streaks(b) == [(0, 370), (373, 739), (740, 750)]
    t = trend.track(b)
    assert sorted(x - b.start for x in t.where) == [*range(364, 370), 737, 738]
    assert list(t.where.values()) == list(range(8))


# --- chọn đồng -----------------------------------------------------------------------------------


def test_eligible_needs_a_year_and_two_million():
    b = daily([1.0] * 500)
    assert trend.eligible(b, b.start + 365) == 5e6 and trend.eligible(b, b.start + 364) == 0
    assert trend.eligible(b, b.start + 499) == 5e6 and trend.eligible(b, b.start + 500) == 0
    for state, want in ((QUIET, 0), (MISSING, 5e6)):  # đã đóng thì thôi; thiếu dòng thì đếm lại
        assert trend.eligible(daily([1.0] * 500, state=[TRADED] * 400 + [state] * 100),
                              D0 - 100) == want
    state = [TRADED] * 500
    state[100] = QUIET
    b = daily([1.0] * 500, state=state)
    assert trend.eligible(b, b.start + 465) == 0 and trend.eligible(b, b.start + 466) == 5e6
    assert trend.eligible(daily([1.0] * 400, quote=2e6), D0 - 101) == 2e6
    assert trend.eligible(daily([1.0] * 400, quote=1_999_999.0), D0 - 101) == 0
    # Trung vị của đúng 30 ngày trước đó, không gồm ngày đang xét.
    quote = [9e9] * 370 + [3e6] * 14 + [4e6] * 2 + [5e6] * 14 + [9e9] * 5
    b = daily([1.0] * 405, quote=quote)
    assert trend.eligible(b, b.start + 400) == 4e6


def test_choose_takes_the_largest_and_breaks_ties_by_name():
    bars = {s: daily([1.0] * 501, symbol=s, quote=q) for s, q in
            (("D", 3e6), ("B", 7e6), ("C", 7e6), ("A", 9e6), ("E", 1e6))}
    assert trend.choose(bars, D0) == ["A", "B", "C", "D"]
    assert trend.choose(bars, D0, 2) == ["A", "B"]
    many = {f"C{i:02d}": daily([1.0] * 501, symbol=f"C{i:02d}") for i in range(25)}
    assert trend.choose(many, D0) == [f"C{i:02d}" for i in range(20)]


@pytest.mark.parametrize(("tail", "want"), [
    ([TRADED] * 30, 29), ([TRADED] * 10 + [QUIET] * 20, 9), ([TRADED] * 10, 9),
    ([TRADED] * 10 + [QUIET] * 5 + [TRADED] * 15, None), ([QUIET] * 30, None),
    ([TRADED] * 10 + [MISSING] * 5 + [TRADED] * 15, None),
    ([TRADED] * 10 + [MISSING] * 25 + [TRADED] * 15, None),
    ([TRADED] * 10 + [QUIET] * 25 + [TRADED] * 15, 9), ([], None)])
def test_last_day_of_a_month(tail, want):
    b = Daily("A", D0, *([[1.0] * len(tail)] * 5), tail)
    got = trend.last_day(b, D0, D0 + 30)
    assert got == (None if want is None else D0 + want)


def test_funding_gaps():
    a, h = D0, D0 * 24
    assert trend.funding_ok([h + 8, h + 16, h + 24], a, a)
    assert trend.funding_ok([h + 8, h + 16], a, a)  # kho hết trước kỳ 00:00 cuối cùng
    assert not trend.funding_ok([h, h + 16], a, a)
    assert not trend.funding_ok([h + 8], a, a) and not trend.funding_ok([], a, a)
    assert not trend.funding_ok([h + 8, h + 15, h + 24], a, a)
    assert not trend.funding_ok([h + 9, h + 16, h + 24], a, a)
    assert trend.by_day({h: 1.0, h + 1: 2.0, h + 24: 3.0, h + 25: 4.0}) == {
        a - 1: [1.0], a: [2.0, 3.0], a + 1: [4.0]}


def test_build_drops_a_coin_without_data_and_does_not_replace_it():
    bars = {f"C{i:02d}": daily([1.0 + j % 5 for j in range(700)], symbol=f"C{i:02d}",
                               quote=9e6 - i) for i in range(22)}
    hours = {h: 0.0 for h in range((D0 - 5) * 24, (D0 + 40) * 24, 8)}
    rates = {s: hours for s in bars} | {"C03": {h: x for h, x in hours.items() if h % 24}}
    m = trend.build(bars, rates, D0, D0 + 30)
    (month,) = m.months
    assert month.dropped == ("C03",) and len(month.coins) == 19 and "C20" not in month.coins
    assert month[:2] == (D0, D0 + 30) and set(m.tracks) == set(month.coins) == set(m.funding)


# --- một đồng, số tính tay -----------------------------------------------------------------------


def test_flat_price_loses_only_costs():
    r = simulate(market(coin()))
    first = -FULL * IN
    assert r.daily[0] == approx(first) and r.daily[1:3] == [approx(0)] * 2
    w = FULL / (1 + first)  # vốn co lại vì phí nên phần của vốn nhích lên, chưa tới ngưỡng 20 %
    assert r.gross == [approx(FULL), *[approx(w)] * 3]
    assert r.daily[3] == approx(-w * (1 - 0.999 * 0.9995))  # ngày cuối cả bài đóng hết
    (h,) = r.holdings
    assert (h.symbol, h.side, h.first, h.last, h.stops) == ("AUSDT", 1, D0, D0 + 3, 0)
    assert h.pnl == approx(sum(r.daily)) and h.funding == 0
    assert r.risk[0] == approx(FULL * UNIT) and r.capped == 0
    assert r.traded == approx(FULL + w) and r.costs == approx(FULL * IN + w * 0.999 * 0.0005)


def test_long_and_short_follow_the_price():
    up = simulate(market(coin(opens=(100.0, 103.0, 103.0, 103.0), closes=(102.0, 103, 103, 103))))
    w = FULL
    e = 1 - w * IN + w * 0.02
    assert up.daily[0] == approx(e - 1)
    assert up.daily[1] == approx(w * 0.01 / e)  # giá nhảy từ 102 lúc đóng lên 103 lúc mở
    down = simulate(market(coin(opens=(100.0, 97.0, 97.0, 97.0), closes=(98.0, 97, 97, 97),
                                signals=DOWN)))
    assert down.daily[0] == approx(-w * IN + w * 0.02) and down.holdings[0].side == -1
    assert down.daily[1] == approx(w * 0.01 / (1 - w * IN + w * 0.02))
    assert down.daily[3] == approx(-down.gross[3] * (1.001 * 1.0005 - 1))


def test_size_is_the_mean_of_nine_windows_and_the_vol_target():
    five = (1, 1, 1, 1, 1, -1, -1, -1, -1)
    assert simulate(market(coin(signals=five))).gross[0] == approx(FULL / 9)
    assert simulate(market(coin(signals=(1, 0, 0, 0, 0, 0, 0, 0, 0)))).gross[0] == approx(FULL / 9)
    assert simulate(market(coin(signals=OUT))).gross == [0] * 4
    assert simulate(market(coin(sd=0.001))).gross[0] == approx(2 / 20)  # tối đa 200 %
    assert simulate(market(coin(sd=0.0))).gross[0] == approx(2 / 20)
    r = simulate(market(coin(signals=five)), replace(BASE, windows=(5, 360)))
    assert r.gross[0] == 0
    assert simulate(market(coin(signals=five)), replace(BASE, windows=(5,))).gross[0] == approx(
        FULL)


def test_a_stop_wider_than_sixty_percent_is_not_opened():
    assert simulate(market(coin(sd=0.15))).gross[0] > 0
    assert simulate(market(coin(sd=0.1501))).gross == [0] * 4
    r = simulate(market(coin(sd=[0.10, 0.10, 0.16])))  # đang giữ mà vượt thì đóng
    assert r.gross[1] > 0 and r.gross[2] == 0 and r.holdings[0].last == D0 + 1


def shape(t, day, **kw):
    i = D0 + day - t.bars.start
    for k, v in kw.items():
        getattr(t.bars, k)[i] = v
    return t


def test_long_stop_at_the_level_and_back_the_next_day():
    t = shape(coin(), 1, low=100 * (1 - STOP), close=95.0)
    r = simulate(market(t))
    w = r.gross[1]
    out = 0.92 * 0.995
    assert r.daily[1] == approx(-w * (1 - out + out * 0.0005))
    assert r.gross[2] == approx(FULL)  # hôm sau mở lại ở giá mở, không ăn theo giá đóng 95
    assert r.daily[2] == approx(-FULL * IN)
    (h,) = r.holdings  # các ngày liền nhau, cùng chiều: vẫn là một lượt giữ
    assert h.stops == 1 and h.last == D0 + 3 and h.pnl == approx(sum(r.daily))
    assert simulate(market(shape(coin(), 1, low=92.001))).holdings[0].stops == 0
    assert simulate(market(t), replace(BASE, use_stop=False)).holdings[0].stops == 0


def test_short_stop_and_a_high_does_not_stop_a_long():
    t = shape(coin(signals=DOWN), 1, high=108.0)
    r = simulate(market(t))
    out = 1.08 * 1.005
    assert r.holdings[0].stops == 1
    assert r.daily[1] == approx(-r.gross[1] * (out - 1 + out * 0.0005))
    assert simulate(market(shape(coin(), 1, high=200.0))).holdings[0].stops == 0
    assert simulate(market(shape(coin(signals=DOWN), 1, low=50.0))).holdings[0].stops == 0


def test_stopped_and_signal_gone_ends_the_holding():
    t = shape(coin(signals=[UP, UP, OUT, UP]), 1, low=90.0)
    r = simulate(market(t))
    assert [(h.first - D0, h.last - D0) for h in r.holdings] == [(0, 1), (3, 3)]
    assert r.gross[2] == 0 and r.daily[2] == 0


def test_stopped_on_the_last_listed_day_and_back_later_is_a_new_holding():
    t = shape(coin(), 0, low=90.0)
    months = [Month(D0, D0 + 1, ("AUSDT",), ()), Month(D0 + 1, D0 + 2, (), ()),
              Month(D0 + 2, D0 + 4, ("AUSDT",), ())]
    r = simulate(market(t, months=months))
    assert [(h.first - D0, h.last - D0, h.stops) for h in r.holdings] == [(0, 0, 1), (2, 3, 0)]
    assert r.gross[1] == 0


def test_funding_sign_and_stop_day():
    pay = {"AUSDT": {D0 + 1: [0.001, 0.002], D0 + 2: [-0.0005]}}
    r = simulate(market(coin(), funding=pay))
    assert r.daily[1] == approx(-r.gross[1] * 0.003) and r.daily[2] == approx(r.gross[2] * 0.0005)
    assert r.holdings[0].funding == approx(r.daily[1] + r.daily[2])
    r = simulate(market(coin(signals=DOWN), funding=pay))
    assert r.daily[1] == approx(r.gross[1] * 0.003)
    # Ngày chạm SL: khoản phải trả tính đủ, khoản được nhận không tính.
    both = {"AUSDT": {D0 + 1: [0.001, -0.004]}}
    free = simulate(market(shape(coin(), 1, low=92.0)))
    r = simulate(market(shape(coin(), 1, low=92.0), funding=both))
    assert r.daily[1] - free.daily[1] == approx(-r.gross[1] * 0.001)


def test_signal_flip_closes_and_opens():
    r = simulate(market(coin(signals=[UP, DOWN])))
    e = 1 - FULL * IN
    assert [(h.side, h.first - D0, h.last - D0) for h in r.holdings] == [(1, 0, 0), (-1, 1, 3)]
    old = FULL / e
    assert r.daily[1] == approx(-(old + FULL) * IN)
    assert r.holdings[0].pnl == approx(-FULL * IN - old * IN)
    assert sum(h.pnl for h in r.holdings) == approx(sum(r.daily))
    assert r.costs == approx((FULL + old + FULL) * IN + r.gross[3] * 1.001 * 0.0005)


def test_only_a_changed_window_or_a_twenty_percent_drift_trades():
    big = FULL * 0.02 / 0.0239
    r = simulate(market(coin(sd=[0.02, 0.0239])))
    assert r.gross[1] == approx(FULL / (1 - FULL * IN))  # lệch 19,5 %: để yên
    r = simulate(market(coin(sd=[0.02, 0.0245])))
    assert r.gross[1] == approx(FULL * 0.02 / 0.0245) and big > r.gross[1]
    # Hai khung đổi ngược nhau: trung bình không đổi nhưng vẫn chỉnh.
    a, b = (1, 0, *[1] * 7), (0, 1, *[1] * 7)
    r = simulate(market(coin(signals=[a, b], sd=[0.02, 0.0239])))
    assert r.gross[1] == approx(big * 8 / 9)
    # Khung không dùng mà đổi thì không tính.
    r = simulate(market(coin(signals=[a, b], sd=[0.02, 0.0239])), replace(BASE, windows=(20,)))
    assert r.gross[1] == approx(FULL / (1 - FULL * IN))


def test_contract_that_ends_leaves_at_the_last_close_with_stop_slippage():
    t = coin(opens=(100.0,) * 4, closes=(100.0, 90.0, 100.0, 100.0))
    t.bars.state[3] = t.bars.state[4] = QUIET
    r = simulate(market(shape(t, 1, low=93.0)))
    assert r.daily[1] == approx(-r.gross[1] * (1 - 0.9 * 0.995 * 0.9995))
    assert r.gross[2:] == [0, 0] and r.daily[2:] == [0, 0] and r.holdings[0].stops == 0


def test_coin_that_leaves_the_list_is_closed_at_the_next_open():
    a, b = coin("AUSDT", opens=(100.0, 100.0, 110.0, 100.0), closes=(100, 100, 100, 100)), coin("B")
    months = [Month(D0, D0 + 2, ("AUSDT",), ()), Month(D0 + 2, D0 + 4, ("B",), ("AUSDT",))]
    r = simulate(market(a, b, months=months))
    w = r.gross[1]
    now = 1 + w * 0.10
    assert r.daily[2] == approx(w * 0.10 - w * 1.10 * IN - now * FULL * IN)
    assert [(h.symbol, h.first - D0, h.last - D0) for h in r.holdings] == [
        ("AUSDT", 0, 1), ("B", 2, 3)]
    assert r.holdings[0].pnl == approx(-FULL * IN + w * 0.10 - w * 1.10 * IN)


def test_ten_coins_uses_the_first_ten_and_bigger_slices():
    ts = [coin(f"C{i:02d}") for i in range(12)]
    r = simulate(market(*ts), replace(BASE, coins=10, cap=1.0))
    assert {h.symbol for h in r.holdings} == {f"C{i:02d}" for i in range(10)}
    assert r.gross[0] == approx(10 * FULL * 2)


# --- trần rủi ro ---------------------------------------------------------------------------------


def test_cap_scales_every_coin_equally():
    ts = [coin("A"), coin("B", signals=DOWN), *(coin(f"C{i}") for i in range(8))]
    r = simulate(market(*ts))
    assert 10 * FULL * UNIT > 0.02
    assert r.risk[0] == approx(0.02) and r.gross[0] == approx(0.02 / UNIT)
    assert r.capped == 4 and max(r.risk) <= 0.02 + 1e-12
    assert simulate(market(*ts), replace(BASE, cap=0.05)).gross[0] == approx(10 * FULL)
    # Gấp đôi trượt giá không làm đổi cỡ vị thế, chỉ làm đắt hơn.
    assert simulate(market(*ts), DOUBLED).gross[0] == approx(0.02 / UNIT)
    assert simulate(market(*ts), DOUBLED).daily[0] == approx(-0.02 / UNIT * 0.0025)


def test_drift_above_the_cap_is_cut_back_even_inside_the_band():
    ts = [coin(f"C{i}", sd=[0.02, 0.0225]) for i in range(10)]
    r = simulate(market(*ts))
    far = 0.09
    unit = far + 1.09 * 0.0055 + 0.0015
    assert r.gross[1] == approx(0.02 / unit) and r.risk[1] == approx(0.02)


def test_cap_cut_leaves_smaller_positions_and_a_leaving_coin_alone():
    # B tăng giá 15 %, cả danh mục vượt trần đúng lúc Z rời danh sách.
    ts = [coin(f"C{i}") for i in range(9)]
    b = coin("B", opens=(100.0, 115.0, 115.0, 115.0), closes=(107.0, 115, 115, 115))
    months = [Month(D0, D0 + 1, (*(t.bars.symbol for t in ts), "B", "Z"), ()),
              Month(D0 + 1, D0 + 4, (*(t.bars.symbol for t in ts), "B"), ())]
    z = coin("Z", signals=(1, 0, 0, 0, 0, 0, 0, 0, 0))
    r = simulate(market(*ts, b, z, months=months))
    assert max(r.risk) <= 0.02 + 1e-12
    first = 0.02 / UNIT / (10 + 1 / 9)
    e = 1 + r.daily[0] + first * 8 / 100  # vốn lúc mở ngày hai
    assert (9 + 1.15) * first / e > 0.02 / UNIT  # để yên hết thì vượt trần
    # Cỡ cần có là 1/10 trần; chín đồng kia nhỏ hơn cỡ đó nên để yên, B lớn hơn thì cắt.
    want = 0.02 / UNIT / 10
    assert first * 1.15 / e > want > first / e
    assert r.gross[1] == approx(9 * first / e + want)
    assert next(h for h in r.holdings if h.symbol == "Z").last == D0


# --- bản mua giữ, chỉ mua, dời tín hiệu ----------------------------------------------------------


def test_hold_ignores_signals_and_long_only_drops_shorts():
    ts = market(coin(signals=[DOWN, OUT, UP, DOWN]))
    r = simulate(ts, HOLD)
    assert r.gross[0] == approx(FULL) and len(r.holdings) == 1 and r.holdings[0].side == 1
    mixed = market(coin(signals=(1, 1, 1, -1, -1, -1, 0, 0, 0)))
    assert simulate(mixed).gross[0] == 0
    assert simulate(mixed, replace(BASE, long_only=True)).gross[0] == approx(FULL / 3)


def test_shift_rotates_only_the_signal():
    t = coin(signals=[UP, OUT, OUT, DOWN, OUT, OUT], sd=[0.02, 0.03, 0.02, 0.02, 0.02, 0.02])
    assert [h.side for h in simulate(market(t)).holdings] == [1, -1]
    r = simulate(market(t), BASE, shift=1)  # sáu ngày: ngày đầu lấy tín hiệu ngày cuối
    assert [(h.side, h.first - D0) for h in r.holdings] == [(1, 1)]
    assert r.gross[1] == approx(FULL * 2 / 3)  # độ dao động không dời
    assert simulate(market(t), BASE, shift=6).daily == simulate(market(t)).daily


def random_bars(seed, coins=6, n=460, start=D0 - 400, drift=0.0):
    rng, out = random.Random(seed), {}
    for i in range(coins):
        price, vol, trendy = 100 * math.exp(rng.gauss(0, 1)), rng.uniform(0.02, 0.08), 0.0
        rows = []
        for _ in range(n):
            trendy = 0.97 * trendy + 0.243 * rng.gauss(0, 1)
            end = price * math.exp(drift * vol * trendy + vol * rng.gauss(0, 1))
            rows.append((price, max(price, end) * (1 + abs(rng.gauss(0, vol))),
                         min(price, end) / (1 + abs(rng.gauss(0, vol))), end,
                         rng.uniform(3e6, 9e6)))
            price = end * math.exp(rng.gauss(0, 0.001))
        out[f"C{i}"] = Daily(f"C{i}", start, *map(list, zip(*rows, strict=True)), [TRADED] * n)
    return out


def test_later_prices_never_change_earlier_days():
    bars = random_bars(3)
    rates = {s: {h: 1e-4 for h in range((D0 - 1) * 24, (D0 + 60) * 24 + 1, 8)} for s in bars}
    before = simulate(trend.build(bars, rates, D0, D0 + 30))
    cut = 400 + 12  # từ ngày thứ 13 mọi giá đổi hẳn
    for b in bars.values():
        for k in (b.open, b.high, b.low, b.close):
            k[cut:] = [x * 3 for x in k[cut:]]
    after = simulate(trend.build(bars, rates, D0, D0 + 30))
    assert after.daily[:12] == before.daily[:12] and after.gross[:12] == before.gross[:12]
    assert after.daily[12] != before.daily[12]


def test_parts_always_add_up():
    for seed in range(4):
        bars = random_bars(seed, drift=0.1)
        rates = {s: {h: 3e-4 for h in range((D0 - 1) * 24, (D0 + 60) * 24 + 1, 8)} for s in bars}
        r = simulate(trend.build(bars, rates, D0, D0 + 30))
        assert sum(h.pnl for h in r.holdings) == approx(sum(r.daily)) and r.holdings
        assert max(r.risk) <= 0.02 + 1e-12 and len(r.daily) == 30


# --- thống kê ------------------------------------------------------------------------------------


def test_months_and_weeks():
    r = Result(day_of(date(2026, 6, 28)), [0.1, 0.1, -0.5, 0.2])  # Chủ nhật, rồi thứ Hai
    assert trend.weekly(r) == [approx(0.1), approx(1.1 * 0.5 * 1.2 - 1)]
    ms = [Month(r.first, r.first + 3, (), ()), Month(r.first + 3, r.first + 4, (), ())]
    assert trend.monthly(r, ms) == [approx(1.1 * 1.1 * 0.5 - 1), approx(0.2)]
    assert [trend.date_of(x).isoformat() for x in trend.month_starts(
        day_of(date(2025, 11, 1)), day_of(date(2026, 2, 1)))] == [
            "2025-11-01", "2025-12-01", "2026-01-01", "2026-02-01"]


def test_regression_by_hand(monkeypatch):
    monkeypatch.setattr(delist, "RESAMPLES", 4000)
    assert trend.intercept([1, 3, 5], [0, 1, 2]) == (approx(1), approx(2))
    assert trend.intercept([1, 2, 6], [4, 4, 4]) == (approx(3), 0)
    # Ví dụ tính tay: x = 1..5, y = 2, 1, 4, 3, 5 → a = 0,6; b = 0,8; s² = 1,2; Sxx = 10.
    got = trend.alpha_bound([2, 1, 4, 3, 5], [1, 2, 3, 4, 5], 0.95)
    assert (got["alpha"], got["beta"]) == (approx(0.6), approx(0.8))
    assert got["t"] == pytest.approx(0.6 - 3.18245 * math.sqrt(1.2 * (1 / 5 + 9 / 10)), abs=1e-4)
    assert got["low"] == min(got["t"], got["bootstrap"]) and got["bootstrap"] < 0.6
    rng = random.Random(1)
    xs = [rng.gauss(0, 0.05) for _ in range(68)]
    ys = [0.01 + 0.5 * x + rng.gauss(0, 0.01) for x in xs]
    got = trend.alpha_bound(ys, xs, 0.95)
    assert got["bootstrap"] == pytest.approx(got["t"], abs=0.0006) and 0.005 < got["low"] < 0.01


def held(symbol, pnl, side=1):
    return trend.Holding(symbol, side, D0, D0, pnl)


def test_without_best():
    r = Result(D0, holdings=[held("A", 0.05), held("A", 0.01), held("B", 0.055), held("C", -0.1)])
    no_coin, no_runs = trend.without_best(r)
    assert no_coin == approx(0.015 - 0.06) and no_runs == approx(0.015 - 0.055)
    r = Result(D0, holdings=[held(f"C{i}", 0.001 * i) for i in range(101)])
    assert trend.without_best(r)[1] == approx(0.001 * sum(range(99)))  # 1,01 → bỏ hai lượt
    assert trend.without_best(Result(D0)) == (0.0, 0.0)


def ready(monkeypatch, months=68, dropped=0):
    """Một kết quả đạt cả tám điều, để từng test làm hỏng đúng một điều."""
    monkeypatch.setattr(delist, "RESAMPLES", 2000)
    starts = trend.month_starts()
    ms = [Month(a, z, tuple(f"C{i:02d}" for i in range(20)), ())
          for a, z in zip(starts, starts[1:], strict=False)][:months]
    ms[0] = ms[0]._replace(dropped=("X",) * dropped)
    n, rng = ms[-1].end - trend.START, random.Random(2)
    daily = [0.0004 + rng.gauss(0, 0.002) for _ in range(n)]
    base = Result(trend.START, daily, holdings=[held(f"C{i:02d}", 0.04) for i in range(20)])
    hold = Result(trend.START, [rng.gauss(0, 0.01) for _ in range(n)])
    return dict(market=Market({}, ms, {}), base=base, hold=hold,
                doubled=Result(trend.START, [x - 0.0001 for x in daily]),
                shifted=[0.0] * trend.SHIFTS)


def failed(v):
    return [k for k, ok in v["checks"].items() if not ok]


def test_verdict_passes_only_when_all_eight_hold(monkeypatch):
    k = ready(monkeypatch)
    v = trend.verdict(**k)
    assert v["passed"] and v["result"] == "ĐẠT" and len(v["checks"]) == 8 and not failed(v)
    got = trend.monthly(k["base"], k["market"].months)
    assert v["yearly"] == approx(fmean(got) * 12) and v["months"] == 68
    assert v["recent_yearly"] == approx(sum(got[-20:]) * 12 / 20)
    assert (v["coin_months"], v["dropped"], v["beaten"]) == (1360, 0, 1)
    assert v["ci99"]["low"] == delist.lower_bound(got, 0.99)["low"]
    hold = trend.monthly(k["hold"], k["market"].months)
    assert v["alpha_ci95"] == trend.alpha_bound(got, hold, 0.95)
    assert v["hold_yearly"] == approx(fmean(hold) * 12)
    assert v["double_slip_yearly"] == approx(
        fmean(trend.monthly(k["doubled"], k["market"].months)) * 12)


def test_each_condition_alone_fails_the_verdict(monkeypatch):
    k = ready(monkeypatch)
    daily = k["base"].daily

    def base(xs, **kw):
        return k | {"base": replace(k["base"], daily=xs, **kw)}

    def ends(**kw):
        v = trend.verdict(**kw)
        assert not v["passed"] and v["result"].startswith("KHÔNG ĐẠT")
        return failed(v)

    thin = [x - 0.00033 for x in daily]
    late = trend.RECENT - trend.START
    assert "2_ci99" in ends(**base(thin)) and "8_losses" not in ends(**base(thin))
    assert ends(**k | {"hold": Result(trend.START, daily)}) == ["3_alpha_ci95"]
    mean = trend.verdict(**k)["monthly_mean"]
    assert ends(**k | {"shifted": [0.0] * 990 + [mean] * 10}) == ["4_shifted"]
    assert not failed(trend.verdict(**k | {"shifted": [0.0] * 991 + [mean] * 9}))
    fine = trend.verdict(**k)["recent_yearly"]
    slow = [*daily[:late], *(x - (fine - 0.045) / 365 for x in daily[late:])]
    assert ends(**base(slow)) == ["5_recent"]
    assert ends(**base(daily, holdings=[held("A", 0.5), held("B", -0.1)])) == ["6_without_best"]
    many = [held("A", 0.02) for _ in range(20)] + [held("A", -0.0195) for _ in range(20)]
    many = [replace(h, symbol=f"C{i % 4}") for i, h in enumerate(many)]
    assert trend.without_best(Result(D0, holdings=many))[0] > 0
    assert ends(**base(daily, holdings=many)) == ["6_without_best"]
    one_coin = [held("A", 0.01) for _ in range(99)] + [held("B", -0.01)]
    assert trend.without_best(Result(D0, holdings=one_coin))[1] > 0
    assert ends(**base(daily, holdings=one_coin)) == ["6_without_best"]
    assert ends(**k | {"doubled": Result(trend.START, [-1e-6] * len(daily))}) == ["7_double_slip"]


@pytest.mark.parametrize(("shock", "bad"), [
    ([-0.0499, 0.0525], False), ([-0.0501, 0.0528], True),
    ([-0.033, -0.034, -0.033, 0.034, 0.035, 0.034], False),  # một tuần −9,7 %
    ([-0.036, -0.036, -0.036, 0.037, 0.037, 0.037], True),  # một tuần −10,4 %
    ([-0.012] * 14 + [0.0] * 5 + [0.01215] * 14, False), ([-0.0171] * 14 + [0.0174] * 14, True)])
def test_loss_limits(monkeypatch, shock, bad):
    k = ready(monkeypatch)
    calm = [0.0004 + 0.0003 * math.sin(i) for i in range(len(k["base"].daily))]
    at = day_of(date(2023, 5, 1)) - trend.START  # thứ Hai
    half = len(shock) // 2
    calm[at:at + half] = shock[:half]
    where = at + 7 * ((half + 6) // 7)
    calm[where:where + len(shock) - half] = shock[half:]
    v = trend.verdict(**k | {"base": replace(k["base"], daily=calm)})
    assert v["checks"]["8_losses"] is not bad, (v["worst_day"], v["worst_week"], v["drawdown"])


def test_missing_data_is_never_a_pass(monkeypatch):
    v = trend.verdict(**ready(monkeypatch, dropped=14))  # 14 trên 1374 là 1,02 %
    assert not v["passed"] and v["checks"] == {"1_data": False}
    assert v["result"] == "KHÔNG ĐẠT, thiếu dữ liệu"
    assert trend.verdict(**ready(monkeypatch, dropped=13))["passed"]
    assert not trend.verdict(**ready(monkeypatch, months=67))["passed"]
    k = ready(monkeypatch)
    assert not trend.verdict(**k | {"shifted": [0.0] * 999})["passed"]
    empty = [m._replace(coins=()) for m in k["market"].months]
    assert not trend.verdict(**k | {"market": Market({}, empty, {})})["passed"]
    for name in ("base", "doubled", "hold"):
        broken = replace(k[name], daily=[nan, *k[name].daily[1:]])
        with pytest.raises(ValueError):
            trend.verdict(**k | {name: broken})
    with pytest.raises(ValueError):
        trend.verdict(**k | {"shifted": [nan] * 1000})


# --- đọc file và chạy trọn đường -----------------------------------------------------------------


def pack(name, rows):
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name[:-4] + ".csv", "\n".join(rows) + "\n")
    return buf.getvalue()


class World:
    """Kho giả: ``files`` là đường dẫn → nội dung. Có đồng đóng giữa tháng, tên dùng lại, mất nến,
    mất funding, funding 4 giờ, giờ lệch."""

    def __init__(self, root, seed=1, drift=0.0, coins=12, odd=True):
        rng, self.files, self.root = random.Random(seed), {}, root
        root.mkdir(parents=True)
        lines, start, stop = ["hop_dong,thang_dau,thang_cuoi,loai_vi"], day_of(
            date(2020, 1, 1)), day_of(date(2026, 12, 1))
        market = [rng.gauss(0, 0.015) for _ in range(stop - start)]
        for i in range(coins):
            s = f"C{i:02d}USDT"
            a, z, quiet, gone, step = start + 17 * (i % 3), stop, set(), set(), 8
            no_rate = set()
            if odd and i == 1:  # đóng giữa tháng, sau đó còn dòng nhưng không giao dịch
                quiet = set(range(day_of(date(2024, 5, 14)), stop))
            if odd and i == 2:  # đóng rồi mở lại cùng tên
                quiet = set(range(day_of(date(2022, 3, 10)), day_of(date(2022, 3, 13))))
            if odd and i == 3:
                a, step = day_of(date(2022, 8, 9)), 4
            if odd and i == 4:
                gone = {day_of(date(2025, 2, 11))}
            if odd and i == 5:
                no_rate = {day_of(date(2023, 9, 5))}
            if odd and i == 6:
                z = day_of(date(2025, 7, 1))
            vol, price, trendy, big = rng.uniform(0.02, 0.07), 10 ** rng.uniform(-2, 3), 0.0, 0.0
            days = {}
            for d in range(a, z):
                trendy = 0.98 * trendy + 0.199 * rng.gauss(0, 1)
                end = price * math.exp(drift * vol * trendy + market[d - start]
                                       + vol * rng.gauss(0, 1))
                wick = [abs(rng.gauss(0, vol)) * (4 if rng.random() < 0.02 else 0.5)
                        for _ in range(2)]
                big = 0.95 * big + rng.gauss(0, 0.1)
                turnover = 0.0 if d in quiet else 4e7 * math.exp(big - i / 9)
                if d not in gone:
                    days[d] = (price, max(price, end) * (1 + wick[0]),
                               min(price, end) / (1 + wick[1]), end, turnover)
                price = end * math.exp(rng.gauss(0, 0.0005))
            by_month, rates = {}, {}
            for d, x in days.items():
                m = f"{trend.date_of(d):%Y-%m}"
                by_month.setdefault(m, []).append(
                    f"{d * 86_400_000},{x[0]!r},{x[1]!r},{x[2]!r},{x[3]!r},1,0,{x[4]!r},9,0,0,0")
            for d in range(a, z):
                for h in range(0, 24, step):
                    if not (d in no_rate and h == 8):
                        rates.setdefault(f"{trend.date_of(d):%Y-%m}", []).append(
                            f"{(d * 24 + h) * 3_600_000 + rng.randrange(20)},{step},"
                            f"{rng.gauss(1e-4, 3e-4):.8f}")
            for m, rows in by_month.items():
                head = ["open_time,open,high,low,close,volume,close_time,quote_volume,count,a,b,c"]
                self.add(f"data/futures/um/monthly/klines/{s}/1d/{s}-1d-{m}.zip",
                         (head if m >= "2023" else []) + rows)
            for m, rows in rates.items():
                self.add(f"data/futures/um/monthly/fundingRate/{s}/{s}-fundingRate-{m}.zip", rows)
            lines.append(f"{s},{min(by_month)},{max(by_month)},")
        lines.append("BTCDOMUSDT,2021-06,2026-11,chỉ số")
        self.contracts = root / "hop-dong.csv"
        self.contracts.write_text("\n".join(lines) + "\n")

    def add(self, key, rows):
        self.files[key] = pack(key.rsplit("/", 1)[1], rows)

    def fetch(self, url):
        if "prefix=" in url:
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            return "".join(f"<Key>{k}</Key>" for k in self.files
                           if k.startswith(q["prefix"])).encode()
        k = urllib.parse.unquote(url.split("binance.vision/")[1])
        if k.endswith(".CHECKSUM"):
            return hashlib.sha256(self.files[k[:-9]]).hexdigest().encode() + b"  x"
        return self.files[k]


@pytest.fixture(scope="module")
def fetcher():
    sys.path.insert(0, str(SCRIPTS))
    try:
        import fetch_trend
        yield fetch_trend
    finally:
        sys.path.remove(str(SCRIPTS))


def run_world(w, fetcher, out):
    assert fetcher.main([str(w.root / "data"), "--contracts", str(w.contracts)], w.fetch) == 0
    assert trend_run.main([str(w.root / "data"), "--contracts", str(w.contracts), "--out",
                           str(out), "--draft"]) == 0
    return json.loads((out / "tong-hop.json").read_text())


def cross_check(w, out, shifts=2):
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / "check_trend.py"),
                           str(w.root / "data"), str(w.contracts), str(out), str(shifts)],
                          capture_output=True, text=True)


def small(monkeypatch, shifts=8):
    monkeypatch.setattr(delist, "RESAMPLES", 20_000)
    monkeypatch.setattr(trend, "SHIFTS", shifts)


def test_whole_path_random_prices_fail_and_the_separate_program_agrees(
        tmp_path, fetcher, monkeypatch):
    small(monkeypatch)
    w = World(tmp_path / "w")
    out = tmp_path / "out"
    got = run_world(w, fetcher, out)
    v = got["verdict"]
    assert v["result"] == "KHÔNG ĐẠT" and got["commit"] == "draft" and v["months"] == 68
    assert got["report_only"]["base"]["stops"] > 5 and got["data"]["contracts"] == 12
    lost = {(m["month"], s) for m in got["report_only"]["months"] for s in m["dropped"]}
    assert lost == {("2022-03", "C02USDT"), ("2023-09", "C05USDT"), ("2025-02", "C04USDT")}
    with (out / "dong-moi-thang.csv").open(newline="") as f:
        chosen = {r["thang"]: r["chon"].split() for r in csv.DictReader(f)}
    # Đóng giữa tháng thì giữ tới lúc đóng; tháng sau thôi. Mở lại cùng tên: chờ đủ một năm nữa.
    assert "C01USDT" in chosen["2024-05"] and "C01USDT" not in chosen["2024-06"]
    assert [m for m, x in chosen.items() if "C02USDT" in x and m >= "2022-03"][0] == "2023-04"
    assert "C06USDT" in chosen["2025-06"] and "C06USDT" not in chosen["2025-07"]
    p = cross_check(w, out)
    assert p.returncode == 0 and p.stdout.count("khác nhau 0") == 4, p.stdout + p.stderr


def test_whole_path_strong_trend_passes_and_a_changed_number_is_caught(
        tmp_path, fetcher, monkeypatch):
    small(monkeypatch)
    w = World(tmp_path / "w", seed=4, drift=0.5, odd=False)
    out = tmp_path / "out"
    got = run_world(w, fetcher, out)
    assert got["verdict"]["result"] == "ĐẠT", got["verdict"]
    p = cross_check(w, out)
    assert p.returncode == 0 and p.stdout.rstrip().endswith("\nKHỚP"), p.stdout + p.stderr
    with (out / "ngay.csv").open(newline="") as f:
        rows = list(csv.reader(f))
    rows[900][1] = repr(float(rows[900][1]) + 1e-7)
    with (out / "ngay.csv").open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)
    assert cross_check(w, out, 0).returncode == 1
    # Không ghi đè; danh sách khác bản khóa thì không chạy chính thức.
    where = [str(w.root / "data"), "--contracts", str(w.contracts)]
    with pytest.raises(SystemExit, match="không ghi đè"):
        trend_run.main([*where, "--out", str(out), "--draft"])
    monkeypatch.setattr(trend_run, "code_commit", lambda draft: "abc")
    with pytest.raises(SystemExit, match="đã khóa"):
        trend_run.main([*where, "--out", str(tmp_path / "out2")])
    # Thư mục dữ liệu lệch danh mục, hoặc danh mục thiếu một file luật cần → dừng.
    book = w.root / "data" / "danh-muc.json"
    text = json.loads(book.read_text())
    (w.root / "data" / "thua.zip").write_bytes(b"")
    with pytest.raises(DataError, match="lệch danh mục"):
        trend_run.main([*where, "--out", str(tmp_path / "out2"), "--draft"])
    (w.root / "data" / "thua.zip").unlink()
    for name in ("C03USDT-1d-2023-05.zip",
                 next(n for n in text["files"] if "-fundingRate-2024-" in n)):
        kept = (w.root / "data" / name).read_bytes()
        (w.root / "data" / name).unlink()
        book.write_text(json.dumps(text | {"files": [n for n in text["files"] if n != name]}))
        with pytest.raises(DataError, match="không đúng các file"):
            trend_run.main([*where, "--out", str(tmp_path / "out2"), "--draft"])
        (w.root / "data" / name).write_bytes(kept)
    assert not (tmp_path / "out2").exists()


def test_fetch_records_what_the_archive_does_not_have(tmp_path, fetcher, monkeypatch):
    small(monkeypatch)
    w = World(tmp_path / "w", coins=3, odd=False)
    gone = [k for k in w.files if k.endswith("C01USDT-1d-2024-06.zip")
            or k.endswith("C02USDT-fundingRate-2023-05.zip")]
    for k in gone:
        del w.files[k]
    got = run_world(w, fetcher, tmp_path / "out")
    assert got["verdict"]["result"] == "KHÔNG ĐẠT, thiếu dữ liệu"
    absent = got["data"]["absent"]
    assert absent[0] == "C00USDT-fundingRate-2026-12.zip" and set(absent) == {
        "C01USDT-1d-2024-06.zip", "C02USDT-fundingRate-2023-05.zip",
        *(f"C0{i}USDT-fundingRate-2026-12.zip" for i in range(3))}
    lost = {(m["month"], s) for m in got["report_only"]["months"] for s in m["dropped"]}
    assert lost == {("2024-06", "C01USDT"), ("2023-05", "C02USDT")}
    p = cross_check(w, tmp_path / "out")
    assert p.returncode == 0 and "thiếu dữ liệu: KHỚP" in p.stdout, p.stdout + p.stderr
    # Funding chỉ tải cho tháng được chọn và tháng sau đó.
    names = {p.name for p in (w.root / "data").glob("C01USDT-fundingRate-*.zip")}
    assert min(names) == "C01USDT-fundingRate-2021-04.zip"
    assert "C01USDT-fundingRate-2024-08.zip" not in names


def test_read_daily_keeps_holes_as_missing(tmp_path):
    def row(d, quote):
        return f"{d * 86_400_000},1,2,0.5,1.5,7,0,{quote},1,0,0,0"
    a = day_of(date(2025, 3, 30))
    (tmp_path / "AUSDT-1d-2025-03.zip").write_bytes(pack("AUSDT-1d-2025-03.zip", [
        row(a, 10), row(a + 1, 0)]))
    (tmp_path / "AUSDT-1d-2025-04.zip").write_bytes(pack("AUSDT-1d-2025-04.zip", [
        row(a + 3, 5)]))
    b = trend_run.read_daily(tmp_path.glob("*.zip"), "AUSDT")
    assert (b.start, b.state) == (a, [TRADED, QUIET, MISSING, TRADED])
    assert (b.open[0], b.high[0], b.low[0], b.close[0], b.quote[0]) == (1, 2, 0.5, 1.5, 10)
    assert math.isnan(b.open[2]) and b.high[2] == -inf and b.low[2] == inf
    assert b.traded(a) and not b.traded(a + 1) and not b.traded(a - 1) and not b.traded(a + 4)
    with pytest.raises(DataError):
        trend_run.read_daily([], "AUSDT")
