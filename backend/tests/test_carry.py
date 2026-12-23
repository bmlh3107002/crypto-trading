"""BTE-07: thu funding hai chân, bước 1. Mọi dữ liệu ở đây là giả."""

import csv
import hashlib
import json
import random
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from crypto_trading.backtest import carry, carry_run
from crypto_trading.backtest.carry import (
    COST,
    COST_LOW,
    END,
    GRID,
    MAIN,
    RECENT,
    START,
    UNIT,
    Coin,
    Position,
    Rule,
    hour_of,
    month_of,
    rate,
    simulate,
    time_of,
)
from crypto_trading.backtest.data import DataError, load_rates

SCRIPTS = Path(__file__).parents[1] / "scripts"
T = hour_of(datetime(2024, 3, 11, tzinfo=UTC))  # 00:00, đúng giờ quyết định
ALWAYS = frozenset(range(2019 * 12, 2028 * 12))
HI, MID, LO = rate("0.0005"), rate("0.0002"), rate("0.00005")


def coin(rows: dict[int, int], name="AUSDT", spot=ALWAYS) -> Coin:
    rows = dict(sorted(rows.items()))
    return Coin(name, list(rows), list(rows.values()), frozenset(spot))


def steady(value: int, n: int, *, start=T, every=8) -> dict[int, int]:
    return {start + every * i: value for i in range(n)}


def run(*coins, end=T + 8 * 200, rule=carry.BASE):
    return [(p.coin.symbol, (p.opened - T) // 8, (p.closed - T) // 8, p.reason)
            for p in simulate(coins, rule, start=T, end=end)]


# --- phí, giờ, tỉ lệ -----------------------------------------------------------------------------


def test_costs_and_dates_are_those_of_the_approved_text():
    assert (COST, COST_LOW) == (rate("0.0070"), rate("0.0038"))
    assert (carry.BASE.enter, carry.BASE.leave, carry.BASE.days, carry.BASE.slots) == (
        rate("0.0003"), rate("0.0001"), 3, 5)
    assert (carry.MIN_MAIN, carry.MIN_RECENT, carry.MIN_TRIMMED) == (0.08, 0.05, 0.05)
    assert [time_of(x).date().isoformat() for x in (START, MAIN, RECENT, END)] == [
        "2020-01-01", "2022-01-01", "2025-01-01", "2026-12-01"]


def test_rate_is_exact_or_refused():
    assert rate("0.00010000") == 10**8 and rate("1e-05") == 10**7 and rate("-0.02") == -2 * 10**10
    with pytest.raises(ValueError):
        rate("0.0000000000001")
    with pytest.raises(ValueError):
        hour_of(datetime(2024, 1, 1, 0, 30, tzinfo=UTC))
    assert month_of(hour_of(datetime(2024, 1, 31, 23, tzinfo=UTC))) + 1 == month_of(
        hour_of(datetime(2024, 2, 1, tzinfo=UTC)))


# --- funding 3 ngày ------------------------------------------------------------------------------


@pytest.mark.parametrize("every", [1, 2, 4, 8])
def test_three_day_sum_is_the_same_for_every_payment_interval(every):
    # 0,04 % mỗi 8 giờ, chia đều cho các lần thu trong 8 giờ → trung bình vẫn 0,04 %.
    c = coin(steady(rate("0.0004") * every // 8, 30 * 8 // every, every=every))
    got = c.sums(3)
    assert all(x == 9 * rate("0.0004") for t, x in got.items() if t >= T + 72)
    # Mới niêm yết: xét được khi kỳ đầu cách mốc đầu cửa sổ không quá 8 giờ. Lúc đó đồng thu dày hơn
    # mới có (72 − 8 + một kỳ) giờ tiền thu, nên con số chỉ thấp đi, không bao giờ cao lên.
    assert min(got) == T + 64 and got[T + 64] == rate("0.0004") * (64 + every) // 8
    assert all(t % 8 == 0 for t in got)


def test_window_holds_exactly_the_last_72_hours():
    rows = steady(0, 30) | {T + 80: 900, T + 80 + 72: 7}
    got = coin(rows).sums(3)
    assert got[T + 80] == 900 and got[T + 144] == 900  # 72 giờ tới T+144 bắt đầu sau T+72
    assert got[T + 152] == 7  # kỳ ở T+80 vừa đúng 72 giờ trước: đã ra ngoài


def test_changing_interval_midway_keeps_the_sum_right():
    rows = steady(800, 10) | steady(100, 200, start=T + 73, every=1)
    assert coin(rows).sums(3)[T + 96] == 9 * 800


def test_a_gap_over_eight_hours_blocks_until_three_clean_days():
    rows = steady(HI, 40)
    del rows[T + 8 * 15]
    got = coin(rows).sums(3)
    assert T + 8 * 14 in got
    assert not any(T + 8 * k in got for k in range(15, 24))
    assert T + 8 * 24 in got  # cửa sổ mới bắt đầu ngay ở kỳ 16
    rows = steady(HI, 100, every=4)
    del rows[T + 4 * 41]  # đồng thu mỗi 4 giờ mất một kỳ: khoảng cách đúng 8 giờ, vẫn dùng được
    assert T + 4 * 42 in coin(rows).sums(3)
    hourly = steady(LO, 200, every=1)
    for k in range(101, 108):  # mất 7 kỳ: cách nhau 8 giờ
        del hourly[T + k]
    assert T + 112 in coin(hourly).sums(3)
    del hourly[T + 108]  # 9 giờ
    assert T + 112 not in coin(hourly).sums(3)


def test_bad_series_is_refused():
    for hours in ([1, 1], [2, 1]):
        with pytest.raises(ValueError):
            Coin("X", hours, [0, 0], ALWAYS)
    with pytest.raises(ValueError):
        Coin("X", [1, 2], [0], ALWAYS)
    with pytest.raises(ValueError, match="trùng"):
        simulate([coin(steady(HI, 3)), coin(steady(HI, 3))], start=T, end=T + 80)
    with pytest.raises(ValueError, match="đúng giờ"):
        simulate([], start=T + 1, end=T + 80)


# --- mở, đóng ------------------------------------------------------------------------------------


def test_opens_at_the_threshold_not_below():
    assert run(coin(steady(rate("0.0003"), 200))) == [("AUSDT", 8, 199, "END")]
    assert run(coin(steady(rate("0.0003") - 1, 200))) == []


def test_closes_only_below_the_lower_threshold():
    rows = steady(HI, 20) | steady(rate("0.0001"), 180, start=T + 8 * 20)
    assert run(coin(rows)) == [("AUSDT", 8, 199, "END")]
    rows = steady(HI, 20) | steady(rate("0.0001") - 1, 180, start=T + 8 * 20)
    # Kỳ cao cuối cùng (19) ra khỏi cửa sổ ở kỳ 28.
    assert run(coin(rows)) == [("AUSDT", 8, 28, "LOW")]


def test_income_and_cost_by_hand():
    rows = steady(HI, 20) | steady(-MID, 180, start=T + 8 * 20)
    c = coin(rows)
    (p,) = simulate([c], start=T, end=T + 8 * 200)
    # Kỳ 27: 9 kỳ gồm 1 cao và 8 âm: 0,05 − 0,16 < 0,09 → đóng sớm hơn. Đếm tay:
    # tổng = 0,05·(28−k) − 0,02·(k−19) < 0,09 lần đầu ở k = 27 (−0,11)? k=26: 0,10−0,14; k=25:
    # 0,15−0,12=0,03; k=24: 0,20−0,10=0,10 ≥ 0,09.
    assert ((p.opened - T) // 8, (p.closed - T) // 8, p.reason) == (8, 25, "LOW")
    # Thu kỳ 9..25: 11 kỳ × 0,05 % − 6 kỳ × 0,02 %; không gồm kỳ 8 là lúc mở.
    assert p.net(0) == 11 * HI - 6 * MID
    assert p.net(COST) == 11 * HI - 6 * MID - rate("0.007")


def test_net_is_split_by_when_money_moves():
    c = coin(steady(HI, 200))
    p = Position(c, T + 80, T + 160, "LOW")
    half = COST // 2
    assert p.net(COST, T, T + 80) == 0
    assert p.net(COST, T, T + 81) == -half  # phí mở; funding đúng lúc mở không được tính
    assert p.net(COST, T, T + 88) == -half and p.net(COST, T, T + 89) == HI - half
    assert p.net(COST, T + 160, T + 400) == HI - half  # kỳ lúc đóng và phí đóng
    assert p.net(COST, T + 161, T + 400) == 0
    cuts = [T, T + 81, T + 100, T + 121, T + 160, T + 400]
    assert sum(p.net(COST, a, b) for a, b in zip(cuts, cuts[1:], strict=False)) == p.net(COST)
    assert (p.held(T, T + 100), p.held(T + 100, T + 400), p.held(T + 200, T + 300)) == (20, 60, 0)


def test_five_highest_then_by_name_and_never_swapped():
    cs = [coin(steady(rate("0.0004") + i, 200), f"C{i}USDT") for i in range(6)]
    cs.append(coin(steady(rate("0.0004") + 5, 200), "A5USDT"))
    got = run(*cs)
    assert [x[0] for x in got] == ["A5USDT", "C2USDT", "C3USDT", "C4USDT", "C5USDT"]
    assert {x[1:] for x in got} == {(8, 199, "END")}
    # Đồng cao hơn hẳn xuất hiện sau: không đổi chỗ.
    late = coin(steady(10 * HI, 150, start=T + 8 * 50), "ZUSDT")
    assert "ZUSDT" not in {x[0] for x in run(*cs, late)}


def test_a_freed_slot_is_used_at_the_same_moment():
    short = coin(steady(2 * HI, 20) | steady(0, 180, start=T + 8 * 20), "BUSDT")
    others = [coin(steady(HI + i, 200), f"C{i}USDT") for i in range(5)]
    got = run(short, *others)
    assert ("BUSDT", 8, 28, "LOW") in got and ("C0USDT", 28, 199, "END") in got


def test_spot_decides_who_may_open_and_forces_a_close():
    april = month_of(hour_of(datetime(2024, 4, 1, tzinfo=UTC)))
    assert run(coin(steady(HI, 200), spot=())) == []
    k = (hour_of(datetime(2024, 4, 1, tzinfo=UTC)) - T) // 8
    assert run(coin(steady(HI, 200), spot={april - 1})) == [("AUSDT", 8, k, "SPOT")]
    assert run(coin(steady(HI, 200), spot={april})) == [("AUSDT", k, k + 90, "SPOT")]


def test_delisted_while_held_closes_at_the_next_decision_and_pays_the_cost():
    rows = steady(HI, 30)
    rows[T + 8 * 29 + 1] = HI  # kỳ cuối lẻ giờ, rồi hợp đồng ngừng
    (p,) = simulate([coin(rows)], start=T, end=T + 8 * 200)
    assert ((p.closed - T) // 8, p.reason) == (30, "DATA")
    assert p.net(COST) == 22 * HI - COST


def test_data_break_while_held_closes_then_needs_three_clean_days():
    rows = steady(HI, 200)
    del rows[T + 8 * 50]
    assert run(coin(rows)) == [("AUSDT", 8, 50, "DATA"), ("AUSDT", 59, 199, "END")]


def test_last_decision_closes_everything_and_opens_nothing():
    late = coin(steady(HI, 9, start=T + 8 * 191), "BUSDT")  # đủ 3 ngày đúng ở lần cuối
    assert run(coin(steady(HI, 200)), late) == [("AUSDT", 8, 199, "END")]


def test_decisions_do_not_look_ahead():
    rng = random.Random(3)
    rows = {}
    for i in range(12):
        level = [rng.choice([-MID, LO, HI, 2 * HI]) for _ in range(20)]
        rows[f"C{i}USDT"] = {T + 8 * k: level[k // 10] + rng.randrange(LO) for k in range(200)}
    cut = T + 8 * 90
    base = simulate([coin(r, n) for n, r in rows.items()], start=T, end=T + 1600)
    other = simulate([coin({t: x if t <= cut else -x for t, x in r.items()}, n)
                      for n, r in rows.items()], start=T, end=T + 1600)

    def before(ps):
        return [(p.coin.symbol, p.opened, p.closed if p.closed <= cut else None) for p in ps
                if p.opened <= cut]
    assert before(base) == before(other) and len(before(base)) > 10
    assert [(p.opened, p.closed) for p in base] != [(p.opened, p.closed) for p in other]


# --- quy ra phần trăm mỗi năm và bốn điều kiện ---------------------------------------------------


def test_yearly_by_hand():
    # Một đồng giữ trọn 365 ngày, 0,03 % × 3 kỳ mỗi ngày = 32,85 % vị thế; × 2/3 × 1/5 vốn = 4,38 %.
    total = rate("0.0003") * 3 * 365
    assert carry.yearly(total, 0, 365 * 24, 5) == pytest.approx(0.0438)
    assert carry.yearly(total, 0, 2 * 365 * 24, 5) == pytest.approx(0.0219)
    assert carry.yearly(total, 0, 365 * 24, 10) == pytest.approx(0.0219)


def everyday(value, names=5, start=START, end=END):
    n = (end - start) // 8
    return [coin(steady(value, n, start=start), f"C{i}USDT") for i in range(names)]


def test_high_and_steady_funding_passes_low_funding_fails():
    v = carry.verdict(simulate(everyday(HI)))
    assert v["passed"] and v["result"] == "ĐẠT" and all(v["cost_0.70"]["checks"].values())
    # 5 đồng × 0,05 % × 3 × 365 × 2/3 / 5 = 36,5 %, trừ một vòng phí ở cuối.
    assert v["cost_0.70"]["main"] == pytest.approx(0.365, abs=0.002)
    v = carry.verdict(simulate(everyday(rate("0.00029"))))
    assert v["result"] == "KHÔNG ĐẠT" and v["cost_0.38"]["main"] == 0
    assert not any(v["cost_0.70"]["checks"].values())
    assert carry.verdict([])["result"] == "KHÔNG ĐẠT"


def deals(per_quarter, each="0.02", names="ABCDEFGHIJ"):
    """``per_quarter`` lần mở mỗi quý, mỗi lần thu ``each`` trước phí."""
    out = []
    for x, _ in carry.quarters(MAIN, END):
        for i in range(per_quarter):
            o = x + 8 * (i + 1)
            out.append(Position(coin({o + 8: rate(each)}, names[i % len(names)]), o, o + 8, "LOW"))
    return out


def test_each_condition_can_fail_alone():
    def failed(ps):
        return [k for k, ok in carry.check(ps, COST)["checks"].items() if not ok]

    good = deals(20)  # 80 lần mỗi năm × 1,3 % × 2/15 ≈ 14 %/năm
    assert failed(good) == []
    assert failed(deals(9)) == ["1_main"]  # cỡ 6 %/năm, đều
    assert failed([p for p in good if p.opened < RECENT]) == ["2_recent"]
    # Lãi dồn vào vài quý, các quý khác lỗ: trung bình cao nhưng khoảng 99 % chạm dưới 0.
    qs = carry.quarters(MAIN, END)
    lumpy = [Position(coin({p.opened + 8: rate("0.09") if p.opened < qs[2][0]
                            or p.opened >= qs[17][0] else rate("0.001")}, p.coin.symbol),
                      p.opened, p.closed, "LOW") for p in good]
    assert failed(lumpy) == ["3_ci99"]
    one = [Position(Coin("A" if i % 2 else p.coin.symbol, p.coin.hours, p.coin.rates, ALWAYS),
                    p.opened, p.closed, "LOW") for i, p in enumerate(deals(14))]
    assert failed(one) == ["4_trimmed"]


def test_trimmed_by_hand():
    ps = deals(10)  # 20 quý × 10 = 200 lần, 10 đồng mỗi đồng 20 lần
    best = ps[3]  # đồng D
    ps[3] = Position(coin({best.opened + 8: rate("0.5")}, "D"), best.opened, best.closed, "LOW")
    extra = ps[0]
    ps[0] = Position(coin({extra.opened + 8: rate("0.03")}, "A"), extra.opened, extra.closed, "LOW")
    # Bỏ đồng D (20 lần) rồi 1 % của 200 = 2 lần tốt nhất: lần 3 % của A và một lần thường.
    assert carry.trimmed(ps, 0, MAIN, END) == 178 * rate("0.02")
    assert carry.trimmed([], 0, MAIN, END) == 0
    one_more = [*ps, Position(coin({MAIN + 808: 0}, "E"), MAIN + 800, MAIN + 808, "LOW")]
    assert carry.trimmed(one_more, 0, MAIN, END) == 177 * rate("0.02")  # 201 lần → bỏ 3


def test_close_call_is_still_a_failure():
    ps = deals(20, "0.0125")  # 0,55 % sau phí 0,70; 0,87 % sau phí 0,38
    v = carry.verdict(ps)
    assert (v["result"], v["passed"]) == ("KHÔNG ĐẠT, sát ngưỡng", False)
    assert v["cost_0.38"]["passed"] and not v["cost_0.70"]["checks"]["1_main"]


def test_quarters_and_bootstrap():
    qs = carry.quarters(MAIN, END)
    assert len(qs) == 20 and qs[0][0] == MAIN and qs[-1][1] == END
    assert all(a[1] == b[0] for a, b in zip(qs, qs[1:], strict=False))
    assert [(b - a) // 24 for a, b in (qs[0], qs[-1])] == [90, 61]
    # Lãi đều theo giờ: bốc kiểu gì cũng ra một số, kể cả quý cuối ngắn hơn.
    c = coin({t: 1000 for t in range(MAIN, END, 8)})
    p = Position(c, MAIN - 8, END - 8, "END")
    low, high = carry.quarter_bootstrap([p], 0, MAIN, END, 5, resamples=300)
    assert low == pytest.approx(high) == pytest.approx(carry.yearly(3 * 365 * 1000, 0, 8760, 5))
    mixed = deals(3)
    a = carry.quarter_bootstrap(mixed[:20], COST, MAIN, END, 5, resamples=2000)
    assert a == carry.quarter_bootstrap(mixed[:20], COST, MAIN, END, 5, resamples=2000)
    assert a[0] < carry.yearly(sum(p.net(COST) for p in mixed[:20]), MAIN, END, 5) < a[1]
    # 0,5 % mỗi đầu: một quý lãi duy nhất vắng mặt ở (19/20)^20 ≈ 36 % số lần bốc → cận dưới 0.
    assert carry.quarter_bootstrap(mixed[:3], 0, MAIN, END, 5)[0] == 0


# --- báo cáo -------------------------------------------------------------------------------------


def test_report_numbers():
    gone = coin(steady(HI, 300, start=MAIN), "GONEUSDT")
    cs = [*everyday(HI, names=2), gone]
    ps = simulate(cs)
    r = carry.report(cs, ps, {"3 đồng": Rule(slots=3)})
    assert r["coins_used"] == 3 and [s for s, _ in r["top_coins"]] == ["C0USDT", "C1USDT",
                                                                        "GONEUSDT"]
    assert r["top3"] == pytest.approx(r["main"]["yearly"])
    assert r["later_delisted"] == pytest.approx(r["top_coins"][2][1]) and r["later_delisted"] > 0
    assert r["main"]["idle"] == pytest.approx(0.6, abs=0.02) and r["main"]["opened"] == 1
    assert r["main"]["reasons"] == {"DATA": 1}
    assert r["years"]["2020"]["opened"] == 2 and r["years"]["2026"]["opened"] == 0
    # 3 suất thì mỗi suất to hơn 5/3.
    assert r["variants"]["3 đồng"]["main"] == pytest.approx(r["main"]["yearly"] * 5 / 3)
    assert set(carry.VARIANTS) == {"mở 0,02 %", "mở 0,05 %", "đóng 0 %", "đóng 0,02 %",
                                   "trung bình 1 ngày", "trung bình 7 ngày", "3 đồng", "10 đồng"}


# --- đọc file ------------------------------------------------------------------------------------


def month_file(folder, symbol, month, rows, header=True) -> Path:
    p = folder / f"{symbol}-fundingRate-{month}.zip"
    lines = ["calc_time,funding_interval_hours,last_funding_rate"] if header else []
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(p.name.replace("zip", "csv"),
                   "\n".join(lines + [f"{int(ms)},8,{x}" for ms, x in rows]) + "\n")
    return p


H0 = hour_of(datetime(2024, 3, 1, tzinfo=UTC))


def test_load_rates_handles_every_known_oddity(tmp_path):
    h = 3_600_000
    p = month_file(tmp_path, "AUSDT", "2024-03", [
        (H0 * h + 7, "0.00010000"), ((H0 + 8) * h - 5, "1e-05"),
        ((H0 + 8) * h + 9, "-0.0002"),  # trùng giờ, khác số → lấy số thấp
        ((H0 + 16) * h, "0.0001"), ((H0 + 16) * h, "0.0001"),
        ((H0 + 20) * h + 1_200_000, "0.5"),  # lệch 20 phút → bỏ
        ((H0 + 31 * 24) * h - 3, "0.0003")])  # 23:59:59.997 ngày cuối tháng
    q = month_file(tmp_path, "AUSDT", "2024-05", [
        (hour_of(datetime(2024, 5, 1, tzinfo=UTC)) * h, "0.0002")], header=False)
    got, odd = load_rates([q, p], "AUSDT")
    assert got == {H0: Decimal("0.0001"), H0 + 8: Decimal("-0.0002"), H0 + 16: Decimal("0.0001"),
                   H0 + 31 * 24: Decimal("0.0003"), H0 + 61 * 24: Decimal("0.0002")}
    assert list(got) == sorted(got)
    assert odd == {"trùng, khác số": 1, "trùng, cùng số": 1, "lệch giờ": 1}


@pytest.mark.parametrize("ms,x", [("abc", "0.1"), (H0 * 3_600_000, ""), (H0 * 3_600_000, "nan"),
                                  (H0 * 3_600_000, "1"), ((H0 - 8) * 3_600_000, "0.0001"),
                                  ((H0 + 32 * 24) * 3_600_000, "0.0001")])
def test_load_rates_stops_on_nonsense(tmp_path, ms, x):
    p = tmp_path / "AUSDT-fundingRate-2024-03.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("a.csv", f"1709251200000,8,0.0001\n{ms},8,{x}\n")
    with pytest.raises(DataError):
        load_rates([p], "AUSDT")


# --- lệnh ct-carry và chương trình đối chiếu -----------------------------------------------------


@pytest.fixture(scope="module")
def fake(tmp_path_factory):
    """9 đồng giả, đủ kiểu: chu kỳ khác nhau, đổi chu kỳ, đứt, bị gỡ, hết Spot."""
    folder, rng = tmp_path_factory.mktemp("du-lieu"), random.Random(11)
    months = [f"{y}-{m:02d}" for y in range(2021, 2027) for m in range(1, 13)
              if "2021-11" <= f"{y}-{m:02d}" <= "2026-11"]
    book = {}
    for i in range(9):
        name, level = f"C{i}USDT", 0.0002
        mine = months[: 40 if i == 1 else 61]
        for k, month in enumerate(mine):
            if i == 2 and k == 20:  # thiếu hẳn một tháng
                continue
            y, m = map(int, month.split("-"))
            a = hour_of(datetime(y, m, 1, tzinfo=UTC))
            b = hour_of(datetime(y + m // 12, m % 12 + 1, 1, tzinfo=UTC))
            step, rows = (8, 4, 1)[(i + k // 30) % 3], []
            for t in range(a, b, step):
                if t % 240 == 0:
                    level = rng.choice([-0.0003, 0.00005, 0.00009, 0.0004, 0.0009])
                if rng.random() > 0.0005:
                    x = (level + rng.gauss(0, 1e-5)) * step / 8
                    rows.append((t * 3_600_000 + rng.randrange(20), f"{x:.8f}"))
            month_file(folder, name, month, rows)
        book[name] = {"spot": name, "funding": [m for m in mine if not (i == 2 and
                                                                         m == mine[20])],
                      "spot_months": months[5: 40 + 2 * i if i > 3 else 61]}
    (folder / "danh-muc.json").write_text(json.dumps({"coins": book}))
    return folder


def test_command_and_the_separate_program_agree(fake, tmp_path, capsys):
    out = tmp_path / "kq"
    assert carry_run.main([str(fake), "--out", str(out), "--draft"]) == 0
    capsys.readouterr()
    got = json.loads((out / "tong-hop.json").read_text())
    rows = list(csv.DictReader((out / "lan-mo.csv").open()))
    assert got["commit"] == "draft" and got["data"]["coins"] == 9 and len(rows) > 100
    assert {r["ly_do"] for r in rows} == {"LOW", "DATA", "SPOT", "END"}
    assert got["verdict"]["cost_0.38"]["main"] > got["verdict"]["cost_0.70"]["main"]

    def separate():
        return subprocess.run([sys.executable, "-I", str(SCRIPTS / "check_carry.py"), str(fake),
                               str(out)], capture_output=True, text=True)
    p = separate()
    assert p.returncode == 0 and p.stdout.endswith("\nKHỚP\n"), p.stdout + p.stderr
    # Sửa một chút trong kết quả thì chương trình đối chiếu phải thấy.
    text = (out / "lan-mo.csv").read_text()
    (out / "lan-mo.csv").write_text(text.replace(",LOW,", ",END,", 1))
    assert "KHÔNG KHỚP" in separate().stdout
    (out / "lan-mo.csv").write_text(text)
    got["verdict"]["cost_0.70"]["trimmed"] += 1e-6
    (out / "tong-hop.json").write_text(json.dumps(got))
    assert separate().returncode == 1


def test_command_refuses_wrong_files_old_results_and_dirty_code(fake, tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="không ghi đè"):
        carry_run.main([str(fake), "--out", str(tmp_path), "--draft"])
    for name in ("danh-muc.json", "C0USDT-fundingRate-2022-01.zip"):
        (tmp_path / name).write_bytes((fake / name).read_bytes())
    with pytest.raises(DataError, match="thiếu"):
        carry_run.load(tmp_path)
    (tmp_path / "danh-muc.json").write_text('{"coins": {}}')
    with pytest.raises(DataError, match="thừa 1"):
        carry_run.load(tmp_path)

    def dirty(draft):
        raise SystemExit("code chưa commit: không chạy chính thức")
    monkeypatch.setattr(carry_run, "code_commit", dirty)
    with pytest.raises(SystemExit, match="chưa commit"):
        carry_run.main([str(fake), "--out", str(tmp_path / "moi")])
    assert not (tmp_path / "moi").exists()


# --- script tải ----------------------------------------------------------------------------------


@pytest.fixture
def fetcher(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import fetch_funding
    return fetch_funding


def test_spot_names(fetcher):
    spot = {"BTCUSDT", "PEPEUSDT", "1000SATSUSDT", "SATSUSDT", "MOGUSDT", "BABYDOGEUSDT"}
    assert [fetcher.spot_name(p, spot) for p in (
        "BTCUSDT", "1000PEPEUSDT", "1000SATSUSDT", "1000000MOGUSDT", "1MBABYDOGEUSDT", "XAUUSDT")
            ] == ["BTCUSDT", "PEPEUSDT", "1000SATSUSDT", "MOGUSDT", "BABYDOGEUSDT", None]


def test_fetch_lists_downloads_checks_and_resumes(fetcher, tmp_path):
    body, asked = b"zip", []
    keys = {"data/futures/um/monthly/fundingRate/": ["AUSDT", "BUSDC", "CUSDT", "DUSDT"],
            "data/spot/monthly/klines/": ["AUSDT", "CUSDT", "DUSDT"]}
    held = {"data/futures/um/monthly/fundingRate/AUSDT/": ["2019-12", "2026-10", "2026-11",
                                                           "2026-12"],
            "data/spot/monthly/klines/AUSDT/1d/": ["2026-11"],
            "data/futures/um/monthly/fundingRate/CUSDT/": ["2021-01"],
            "data/spot/monthly/klines/CUSDT/1d/": ["2024-01"],  # không trùng tháng nào → bỏ
            "data/futures/um/monthly/fundingRate/DUSDT/": ["2022-05"],
            "data/spot/monthly/klines/DUSDT/1d/": ["2022-05"]}
    bad = [False]

    def fetch(url):
        asked.append(url)
        if url.startswith(fetcher.LIST):
            q = dict(x.split("=") for x in url.split("?")[1].split("&"))
            prefix = q["prefix"].replace("%2F", "/")
            if prefix in keys:  # trang đầu bị cắt sau 1 mục
                names = keys[prefix]
                k = names.index(q["marker"].split("%2F")[-2]) + 1 if q["marker"] else 0
                more = "true" if k + 1 < len(names) else "false"
                return (f"<IsTruncated>{more}</IsTruncated><CommonPrefixes><Prefix>{prefix}"
                        f"{names[k]}/</Prefix></CommonPrefixes>").encode()
            return "".join(f"<Key>{prefix}X-{m}.zip</Key><Key>{prefix}X-{m}.zip.CHECKSUM</Key>"
                           for m in held[prefix]).encode()
        if url.endswith(".CHECKSUM"):
            return (hashlib.sha256(b"other" if bad[0] else body).hexdigest() + "  a.zip").encode()
        return body

    assert fetcher.main([str(tmp_path), "--list-only"], fetch) == 0
    book = json.loads((tmp_path / "danh-muc.json").read_text())["coins"]
    assert book == {"AUSDT": {"spot": "AUSDT", "funding": ["2026-10", "2026-11"],
                              "spot_months": ["2026-11"]},
                    "DUSDT": {"spot": "DUSDT", "funding": ["2022-05"], "spot_months": ["2022-05"]}}
    assert not list(tmp_path.glob("*.zip"))
    fetcher.main([str(tmp_path)], fetch)
    assert sorted(p.name for p in tmp_path.glob("*.zip")) == [
        "AUSDT-fundingRate-2026-10.zip", "AUSDT-fundingRate-2026-11.zip",
        "DUSDT-fundingRate-2022-05.zip"]
    asked.clear()
    fetcher.main([str(tmp_path)], fetch)  # chạy lại: chỉ hỏi mã, không tải lại
    assert len(asked) == 3 and all(u.endswith(".CHECKSUM") for u in asked)
    bad[0] = True
    with pytest.raises(RuntimeError, match="sai mã"):
        fetcher.main([str(tmp_path)], fetch)


def test_grid_matches_the_text():
    assert GRID == 8 and START % 8 == 0 and END % 8 == 0 and UNIT == 10**12
