"""GĐ6 — BTE-01..04: đọc dữ liệu, chạy lệnh trên nến 1 phút, năm điều kiện đạt (case 6-C01..C16)."""

from __future__ import annotations

import json
import random
import zipfile
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from math import inf, isnan, sqrt
from pathlib import Path

import pytest

from crypto_trading.backtest import run as cli
from crypto_trading.backtest import stats
from crypto_trading.backtest.data import (
    MISSING,
    QUIET,
    TRADED,
    DataError,
    h4_candles,
    load_funding,
    load_minutes,
    minute_of,
    time_of,
)
from crypto_trading.backtest.engine import Engine, Market, Trade
from crypto_trading.common.enums import Side, SourceStatus
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.candle import CandleFlag
from crypto_trading.contracts.strategy import TradeProposal, proposal_id
from crypto_trading.risk import policy
from crypto_trading.strategy.breakout import trail

LONG, SHORT, BTC, ETH = Side.LONG, Side.SHORT, "BTCUSDT", "ETHUSDT"
DAY = 1440
COSTS = policy.COSTS
FREE = COSTS.model_copy(update=dict.fromkeys(
    ("taker_fee", "entry_slippage", "stop_slippage", "funding"), D(0)))


# --- đọc dữ liệu ----------------------------------------------------------------------------------

HEADER = "open_time,open,high,low,close,volume,close_time,quote_volume,count,tb,tbq,ignore"


def line(minute, o=100, h=101, lo=99, c=100.5, v=3, ms=0):
    t = minute * 60_000 + ms
    return f"{t},{o},{h},{lo},{c},{v},{t + 59_999},1,1,1,1,0"


def put(folder: Path, name: str, lines, header=HEADER) -> Path:
    p = folder / f"{name}.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(f"{name}.csv", "\n".join(([header] if header else []) + list(lines)) + "\n")
    return p


D1 = minute_of(datetime(2026, 12, 1, tzinfo=UTC))


def day(folder, d, rows=None, **kw):
    a = D1 + (d - 1) * DAY
    rows = [line(a + i) for i in range(DAY)] if rows is None else rows
    return put(folder, f"BTCUSDT-1m-2026-12-{d:02d}", rows, **kw)


def test_loads_files_with_and_without_header_in_any_order(tmp_path):
    files = [day(tmp_path, 2, header=None), day(tmp_path, 1)]
    m = load_minutes(files, BTC)
    assert (m.start, m.end) == (D1, D1 + 2 * DAY)
    assert (m.open[5], m.high[5], m.low[5], m.close[5], m.volume[5]) == (100, 101, 99, 100.5, 3)
    assert m.state.count(TRADED) == 2 * DAY


def test_missing_and_quiet_minutes_are_kept_apart(tmp_path):  # 6-C01
    a = D1
    rows = [line(a + i, v=0 if i == 7 else 1) for i in range(DAY) if i != 5]
    m = load_minutes([day(tmp_path, 1, rows)], BTC)
    assert (m.state[4], m.state[5], m.state[7]) == (TRADED, MISSING, QUIET)
    assert isnan(m.open[5]) and isnan(m.close[5])
    assert (m.high[5], m.low[5]) == (-inf, inf)
    assert m.last_price(a + 6) == 100.5
    with pytest.raises(DataError):
        m.last_price(a)


@pytest.mark.parametrize("rows", [  # 6-C02
    [line(D1), line(D1)],
    [line(D1 + 1), line(D1)],
    [line(D1 + DAY)],
    [line(D1 - 1)],
    [line(D1, ms=1)],
    [f"{D1 * 60_000_000},100,101,99,100,1"],  # micro giây
    [line(D1, h=100.4)], [line(D1, c=98.9)], [line(D1, lo=100.1)], [line(D1, lo=0)],
    [line(D1, v=-1)],
    [line(D1, c="nan")], [line(D1, h="inf")], [line(D1, o="x")], ["1764547200000,1,2"], [""],
])
def test_bad_rows_stop_the_load(tmp_path, rows):
    with pytest.raises(DataError):
        load_minutes([day(tmp_path, 1, rows)], BTC)


def test_missing_file_wrong_pair_and_broken_zip_stop_the_load(tmp_path):
    a, b, c = (day(tmp_path, d) for d in (1, 2, 3))
    with pytest.raises(DataError, match="thiếu"):
        load_minutes([a, c], BTC)
    with pytest.raises(DataError, match="thiếu"):
        load_minutes([a, a], BTC)
    with pytest.raises(DataError, match="không phải"):
        load_minutes([b], ETH)
    with pytest.raises(DataError, match="không có"):
        load_minutes([], BTC)
    raw = bytearray(b.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    b.write_bytes(raw)
    with pytest.raises(DataError):
        load_minutes([a, b], BTC)
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.csv", line(D1 + DAY))
        z.writestr("b.csv", line(D1 + DAY))
    with pytest.raises(DataError, match="2 file"):
        load_minutes([a, b], BTC)
    b.write_bytes(b"x")
    with pytest.raises(DataError, match="hỏng"):
        load_minutes([a, b], BTC)
    with pytest.raises(DataError, match="tên file"):
        load_minutes([tmp_path / "BTCUSDT-1m-x.zip"], BTC)


def test_month_files_join_day_files(tmp_path):
    n = minute_of(datetime(2026, 11, 1, tzinfo=UTC))
    month = put(tmp_path, "BTCUSDT-1m-2026-11", [line(n)])
    december = put(tmp_path, "BTCUSDT-1m-2026-12", [line(D1)])
    m = load_minutes([month, day(tmp_path, 1)], BTC)
    assert (m.start, m.end) == (n, D1 + DAY)
    assert load_minutes([december], BTC).end == minute_of(datetime(2027, 1, 1, tzinfo=UTC))


def test_h4_candles_are_built_from_minutes(tmp_path):
    a, rows = D1, []
    for i in range(DAY):
        if 240 <= i < 480 or i == 480:  # một khung không có gì, khung sau thiếu phút đầu
            continue
        rows.append(line(a + i, o=100 + i % 7 / 10, h=102 + (i == 100), lo=98 - (i == 200) * 0.5,
                         c=100 + i % 11 / 10, v=0.001))
    got = h4_candles(load_minutes([day(tmp_path, 1, rows)], BTC))
    assert [c.open_time.hour for c in got] == [0, 8, 12, 16, 20]
    first = got[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (
        D("100"), D("103"), D("97.5"), D("100.8"), D("0.24"))
    assert got[1].open == D(repr(100 + 481 % 7 / 10))
    assert first.available_at == first.close_time and first.flags == {CandleFlag.BACKFILL}


def test_h4_candle_without_trades_is_flagged(tmp_path):
    m = load_minutes([day(tmp_path, 1, [line(D1 + i, v=0) for i in range(DAY)])], BTC)
    assert CandleFlag.ZERO_VOLUME in h4_candles(m)[0].flags


def funding(folder, rows, name="BTCUSDT-fundingRate-2026-12"):
    return put(folder, name, rows, header="calc_time,funding_interval_hours,last_funding_rate")


def test_funding_times_are_rounded_to_the_hour(tmp_path):
    f = funding(tmp_path, [f"{D1 * 60_000 + 9},8,0.0001", f"{(D1 + 480) * 60_000 - 3},8,-0.0002"])
    assert load_funding([f], BTC) == [(D1, 0.0001), (D1 + 480, -0.0002)]


@pytest.mark.parametrize("rows", [
    [f"{(D1 + 1) * 60_000},8,0.0001"], [f"{D1 * 60_000},8,0.06"], [f"{D1 * 60_000},8"],
    [f"{D1 * 60_000},8,x"], [f"{D1 * 60_000},8,0.0001"] * 2, [f"{(D1 - 480) * 60_000},8,0.0001"]])
def test_bad_funding_stops_the_load(tmp_path, rows):
    with pytest.raises(DataError):
        load_funding([funding(tmp_path, rows)], BTC)


def test_minute_helpers():
    at = datetime(2026, 12, 1, tzinfo=UTC)
    assert time_of(minute_of(at)) == at
    with pytest.raises(ValueError):
        minute_of(datetime(2026, 12, 1, 0, 0, 1, tzinfo=UTC))


# --- chạy lệnh ------------------------------------------------------------------------------------

T = D1 + 2 * DAY  # giờ đóng của nến tín hiệu


def world(moves=(), *, symbol=BTC, base=103.0, days=6, rates=None, tick="0.1"):
    """Giá đứng ở ``base``; ``moves``: {phút tính từ T: (o, h, l, c)} hoặc giá đứng mới từ đó."""
    from array import array

    from crypto_trading.backtest.data import Minutes
    n, start = days * DAY, D1
    o, h, lo, c = (array("d", [base]) * n for _ in range(4))
    m = Minutes(symbol, start, o, h, lo, c, array("d", [1.0]) * n, bytearray([TRADED]) * n)
    for at, x in sorted(dict(moves).items()):
        i = T - start + at
        if isinstance(x, tuple):
            o[i], h[i], lo[i], c[i] = x
        elif x is None:
            m.state[i], o[i], h[i], lo[i], c[i] = (
                MISSING, float("nan"), float("-inf"), float("inf"), float("nan"))
        else:
            for a in (o, h, lo, c):
                a[i:] = array("d", [float(x)]) * (n - i)
    if rates is None:
        rates = [(t, 0.0) for t in range(D1, D1 + n, 480)]
    return Market(m, h4_candles(m), rates, D(tick))


def offer(side=LONG, close="103", level="101", atr="2", stop=None, *, symbol=BTC, at=T):
    t, c = time_of(at), D(close)
    return TradeProposal(
        proposal_id=proposal_id("x", symbol, t), strategy="x", symbol=symbol, side=side,
        bar_close=t, created_at=t + timedelta(minutes=1), expires_at=t + timedelta(minutes=60),
        close=c, level=D(level), atr=D(atr), stop=D(stop) if stop else c - side.sign * 2 * D(atr),
        max_drift=D(atr) / 2)


def hold(side, stop, rows):
    """Không dời SL: tách phần đang thử khỏi luật dời SL."""
    return stop


SELL = {"side": SHORT, "close": "103", "level": "105"}


def one(market, p=None, *, costs=COSTS, move=hold, **kw) -> Trade:
    p = p or offer()
    got = Engine({p.symbol: market}, costs, move, **kw).run([p])
    assert len(got.trades) == 1, got.skipped
    return got.trades[0]


def test_long_stopped_out_matches_a_hand_calculation():  # 6-C03
    m = world({1: (103.2, 103.2, 103.2, 103.2), 30: (99.5, 99.5, 98.9, 99.2)})
    t = one(m)
    # SL = 103 − 2×2 = 99. Vào 103,2 × 1,0002 = 103,22064; ra 99 × 0,999 = 98,901.
    assert (t.entry, t.exit, t.stop, t.reason, t.price) == (T + 1, T + 30, D("99"), "STOP", 103)
    assert t.entry_fill == pytest.approx(103.22064) and t.exit_fill == pytest.approx(98.901)
    assert t.fees == pytest.approx(0.0005 * (103.22064 + 98.901))
    assert t.net == pytest.approx(98.901 - 103.22064 - 0.10106082)
    assert t.r == pytest.approx(-4.42070082 / 4)
    assert t.gross_r == pytest.approx((99 - 103.2) / 4)
    assert (t.risk, t.funding, t.trailed, t.closes) == (4, 0, False, ())


def test_short_stopped_out_matches_a_hand_calculation():
    m = world({30: (106.5, 107.1, 106.5, 107)})
    t = one(m, offer(**SELL))
    # SL = 107. Vào 103 × 0,9998 = 102,9794; ra 107 × 1,001 = 107,107.
    assert (t.stop, t.reason, t.exit) == (D("107"), "STOP", T + 30)
    assert t.net == pytest.approx(102.9794 - 107.107 - 0.0005 * (102.9794 + 107.107))
    assert t.r == pytest.approx(t.net / 4)


def test_touching_the_stop_exactly_counts():
    assert one(world({9: (103, 103, 99, 103)})).exit == T + 9
    assert one(world({9: (103, 103, 99.1, 103)})).reason == "END"
    assert one(world({9: (103, 107, 103, 103)}), offer(**SELL)).exit == T + 9
    assert one(world({9: (103, 106.9, 103, 103)}), offer(**SELL)).reason == "END"


@pytest.mark.parametrize("p,move,raw", [
    (offer(), (97, 98, 96, 98), 97), (offer(**SELL), (109, 110, 108, 108), 109)])
def test_price_jumping_over_the_stop_fills_at_the_worse_open(p, move, raw):  # 6-C04
    t = one(world({9: move}), p)
    assert (t.reason, t.exit_raw) == ("GAP", raw)
    assert t.exit_fill == pytest.approx(raw * (1 - p.side.sign * 0.001))


def test_worst_fill_uses_the_far_end_of_the_minute():
    assert one(world({9: (103, 103, 95, 98)}), worst_fill=True).exit_raw == 95
    assert one(world({9: (103, 111, 103, 104)}), offer(**SELL), worst_fill=True).exit_raw == 111


def test_stop_can_be_hit_in_the_entry_minute():  # 6-C05
    t = one(world({1: (103, 104, 98, 103)}))
    assert (t.entry, t.exit, t.reason) == (T + 1, T + 1, "STOP")


def test_stop_does_not_look_before_the_entry():
    assert one(world({0: (103, 103, 90, 103)}), gates=False).reason == "END"


def test_stop_is_put_on_the_tick_toward_the_price():
    assert one(world(), offer(stop="98.93")).stop == D("99.0")
    assert one(world(), offer(**SELL, stop="107.07")).stop == D("107.0")


def test_trailing_stop_follows_the_real_rule_one_minute_after_the_close():  # 6-C06
    """10 nến sau, đáy 10 nến là 109,4: SL dời lên đó và khớp khi giá quay về."""
    m = world({5: 110.0, 2400: (109.9, 110, 109.4, 110), 2640: (109.4, 110, 109.4, 110),
               2641: (109.5, 109.5, 109.3, 109.5)}, days=8)
    t = one(m, move=trail, gates=False)
    # Nến H4 thứ 11 sau tín hiệu đóng ở T+2640: cửa sổ 10 nến không còn nến đầu (đáy 103).
    assert (t.reason, t.trailed, t.exit_raw, t.exit) == ("STOP", True, 109.4, T + 2641)
    assert len(t.closes) == 11 and t.closes[0] == 110 and t.stop == D("99")


def test_trailed_stop_already_passed_closes_at_the_market():
    m = world({5: 110.0, 2641: 109.0}, days=8)
    t = one(m, move=trail, gates=False)
    assert (t.reason, t.exit, t.exit_raw, t.trailed) == ("GAP", T + 2641, 109, True)


def test_a_missing_h4_candle_keeps_the_old_stop():  # 6-C07
    m = world({5: 110.0, 2641: 109.0}, days=8)
    gap = [c for c in m.bars if minute_of(c.open_time) != T + 1200]
    assert one(m, move=trail, gates=False).exit == T + 2641
    # Phải đủ 10 nến liền nhau **sau** chỗ thiếu mới dời: nến mở T+1440 .. T+3600.
    t = one(replace(m, bars=gap), move=trail, gates=False)
    assert t.closes and t.exit == T + 3841


def test_missing_minutes_never_hit_the_stop_but_the_next_one_does():
    t = one(world({9: None, 10: (97, 97, 96, 97)}))
    assert (t.exit, t.reason) == (T + 10, "GAP")


def test_position_open_at_the_end_is_closed_at_the_last_price():
    m = world({100: 105.0})
    t = one(m)
    assert (t.reason, t.exit, t.exit_raw) == ("END", m.minutes.end - 1, 105)


def test_funding_is_paid_while_held_and_received_on_the_other_side():  # 6-C08
    """Thu ở T, T+480, T+960: vào T+1, ra T+960 → trả hai kỳ sau; kỳ T không tính."""
    rates = [(T - 480, 0.0), (T, 0.0002), (T + 480, 0.0001), (T + 960, -0.0002), (T + 1440, 0.01)]
    moves = {480: 104.0, 960: (104, 104, 98, 104)}
    assert one(world(moves, rates=rates)).funding == pytest.approx(104 * 0.0001 - 104 * 0.0002)
    up = {480: 104.0, 960: (104, 108, 104, 104)}
    t = one(world(up, rates=rates), offer(**SELL))
    assert t.exit == T + 960 and t.funding == pytest.approx(-104 * 0.0001 + 104 * 0.0002)
    assert t.net == pytest.approx(t.entry_fill - t.exit_fill - t.fees - t.funding)


def test_funding_uses_the_last_price_when_that_minute_is_missing():
    rates = [(T, 0.0), (T + 480, 0.0001)]
    assert one(world({300: 105.0, 480: None}, rates=rates)).funding == pytest.approx(0.0105)


# --- vào lệnh -------------------------------------------------------------------------------------


def first_entry(market, p=None, **kw):
    p = p or offer()
    return Engine({p.symbol: market}, COSTS, hold, **kw).enter(p)


def test_enters_one_minute_after_the_close_at_the_next_open():
    assert first_entry(world()) == (T + 1, None)


@pytest.mark.parametrize("moves,why,at", [  # 6-C09
    ({0: (103, 103, 101, 101)}, "BACK_INSIDE", 2),
    ({0: (103, 104.1, 103, 104.1)}, "TOO_FAR", 2),
    ({0: None}, "PRICE_STALE", 2),
    ({1: None}, "PRICE_STALE", 3),
])
def test_waits_until_every_condition_holds(moves, why, at):
    assert first_entry(world(moves), gates=False) == (T + at, why)


def test_the_first_reason_to_wait_is_the_one_reported():
    m = world({0: (103, 103, 101, 101), 2: None})
    assert first_entry(m, gates=False) == (T + 4, "BACK_INSIDE")


def test_a_minute_without_trades_is_not_a_price():
    m = world()
    m.minutes.state[T - D1] = QUIET
    assert first_entry(m) == (T + 2, "PRICE_STALE")


def test_gives_up_after_sixty_minutes():  # 6-C10
    m = world({0: 101.0, 58: 103.0})
    assert first_entry(m, gates=False) == (T + 59, "BACK_INSIDE")
    m = world({0: 101.0, 59: 103.0})
    assert first_entry(m, gates=False) == (None, "BACK_INSIDE")
    got = Engine({BTC: m}, COSTS, hold).run([offer()])
    assert (got.trades, got.skipped, got.waited) == (
        [], Counter({"BACK_INSIDE": 1, "OTHER_PAIR": 0}), Counter({"BACK_INSIDE": 1}))


@pytest.mark.parametrize("rate,ok", [(0.0003, False), (-0.0003, False), (0.00029, True)])
def test_high_funding_blocks_and_only_known_funding_counts(rate, ok):  # 6-C11
    known = world(rates=[(T, rate), (T + 480, 0.0)])
    assert (first_entry(known)[0] is not None) is ok
    assert first_entry(known, gates=False) == (T + 1, None)
    # Funding của kỳ sau chưa biết lúc này thì không được dùng.
    assert first_entry(world(rates=[(T, 0.0), (T + 480, rate)])) == (T + 1, None)
    assert first_entry(world(rates=[(T + 480, 0.0)])) == (None, "FUNDING_UNKNOWN")
    # Thiếu đúng kỳ vừa thu: số cũ hơn 8 giờ không dùng được. Còn trong 8 giờ thì được.
    assert first_entry(world(rates=[(T - 480, 0.0)])) == (None, "FUNDING_UNKNOWN")
    assert first_entry(world(rates=[(T - 240, 0.0)])) == (T + 1, None)


def test_strong_moves_block_for_thirty_quiet_minutes():  # 6-C12
    """Đợt mạnh ở nến 5 phút đóng lúc T−5; ba nến 15 phút cuối cùng có nó đóng lúc T+5."""
    m = world({-10: (103, 103.8, 102.2, 103)})
    assert first_entry(m) == (T + 35, "VOLATILITY")
    assert first_entry(m, gates=False) == (T + 1, None)
    # Ngưỡng của BTC là 1,5 %: 1,49 % thì không chặn.
    assert first_entry(world({-10: (103, 103.75, 102.24, 103)})) == (T + 1, None)
    eth = world({-10: (103, 103.8, 102.2, 103)}, symbol=ETH)
    assert first_entry(eth, offer(symbol=ETH)) == (T + 1, None)


def test_strong_move_in_the_running_bar_counts_only_minutes_already_seen():
    spike = (103, 103.8, 102.2, 103)
    assert first_entry(world({1: spike})) == (T + 1, None)
    assert first_entry(world({0: spike}))[1] == "VOLATILITY"


def test_five_minutes_without_data_block():
    m = world({-20 + i: None for i in range(5)})
    assert first_entry(m)[1] == "VOLATILITY_UNKNOWN"
    assert first_entry(m)[0] == T + 30


def both(btc, eth, *ps, **kw):
    return Engine({BTC: btc, ETH: eth}, COSTS, hold, **kw).run(ps)


def test_same_candle_picks_eth():  # 6-C13
    got = both(world(), world(symbol=ETH), offer(), offer(symbol=ETH))
    assert [t.symbol for t in got.trades] == [ETH] and got.skipped["OTHER_PAIR"] == 1


def test_one_position_at_a_time_across_pairs():  # 6-C14
    p = [offer(), offer(symbol=ETH, at=T + 240), offer(symbol=ETH, at=T + 480)]
    eth = world(symbol=ETH)
    # BTC ra trong phút T+479 → rảnh khi biết nến T+480; ra ở phút T+481 thì nến đó đã bị bỏ.
    free = both(world({479: (103, 103, 98, 103)}), eth, *p)
    assert [(t.symbol, t.signal) for t in free.trades] == [(BTC, T), (ETH, T + 480)]
    assert free.skipped["IN_POSITION"] == 1
    assert len(both(world({480: (103, 103, 98, 103)}), eth, *p).trades) == 2
    assert len(both(world({481: (103, 103, 98, 103)}), eth, *p).trades) == 1


def test_results_do_not_change_when_the_future_changes():  # 6-C15
    rng = random.Random(5)
    price, moves = 103.0, {}
    for i in range(1, 5 * DAY):
        price = max(50.0, price + rng.choice((-0.1, 0.1)))
        moves[i] = (price, price + 0.1, price - 0.1, price)
    full = one(world(moves, days=8), costs=FREE)
    assert full.reason == "STOP"
    cut = {k: v for k, v in moves.items() if k + T <= full.exit}
    assert one(world(cut | {full.exit - T + 1: 500.0}, days=8), costs=FREE) == full


# --- thống kê -------------------------------------------------------------------------------------


def trade(r, entry=T, side=LONG, symbol=BTC, hold=60, **kw) -> Trade:
    """Lệnh giá 100, SL cách 2, lãi đúng ``r`` R sau mọi chi phí."""
    s = side.sign
    return Trade(**{
        "symbol": symbol, "side": side, "signal": entry - 1, "entry": entry, "exit": entry + hold,
        "price": 100.0, "stop": D(100 - s * 2), "entry_raw": 100.0, "exit_raw": 100 + s * 2 * r,
        "entry_fill": 100.0, "exit_fill": 100 + s * 2 * r, "fees": 0.0, "funding": 0.0,
        "reason": "STOP", "trailed": False, "closes": ()} | kw)


def test_summary_matches_a_hand_calculation():
    s = stats.summary([trade(x) for x in (3, -1, -1, 1)])
    assert (s["n"], s["mean"], s["win_rate"], s["avg_win"], s["avg_loss"]) == (4, .5, .5, 2, -1)
    sd = sqrt((6.25 + 2.25 + 2.25 + .25) / 3)
    assert s["low"] == pytest.approx(.5 - 1.96 * sd / 2)
    assert s["high"] == pytest.approx(.5 + 1.96 * sd / 2)
    assert (s["best"], s["worst"], s["total"]) == (3, -1, 2)
    assert stats.summary([]) == {"n": 0, "mean": None}
    flat = stats.summary([trade(2), trade(0)])
    assert (flat["win_rate"], flat["avg_win"], flat["avg_loss"]) == (.5, 2, 0)


def test_month_bootstrap_keeps_months_together():
    a, b = T, T + 40 * DAY
    same = [trade(1, a), trade(-1, a)] * 20 + [trade(1, b), trade(-1, b)] * 20
    assert stats.month_bootstrap(same, resamples=200) == (0, 0)
    split = [trade(1, a)] * 40 + [trade(-1, b)] * 40
    assert stats.month_bootstrap(split, resamples=200) == (-1, 1)
    assert stats.month_bootstrap(split, resamples=50) == stats.month_bootstrap(split, resamples=50)


def test_month_bootstrap_covers_ninety_five_percent():
    """40 tháng, mỗi tháng nhiều lệnh ở nhiều ngày: khoảng phải cỡ ±1,96 sai số chuẩn theo tháng."""
    first = datetime(2022, 1, 10, tzinfo=UTC)
    rng, months = random.Random(1), [i for i in range(40)]
    level = [rng.gauss(0, 1) for _ in months]
    ts = [trade(level[i], minute_of(first.replace(year=2022 + i // 12, month=i % 12 + 1)) + d * DAY)
          for i in months for d in range(5)]
    low, high = stats.month_bootstrap(ts, resamples=4000)
    mean = sum(level) / 40
    se = sqrt(sum((x - mean) ** 2 for x in level)) / 40
    assert low == pytest.approx(mean - 1.96 * se, abs=0.12 * se)
    assert high == pytest.approx(mean + 1.96 * se, abs=0.12 * se)


def test_drawdown_is_the_deepest_not_the_last():
    assert stats._worst([100, 120, 90, 150, 140]) == pytest.approx(.25)
    assert stats._worst([100, 110]) == 0


def money(trades, percent="2", **kw):
    return stats.equity(trades, D(percent), rules=cli.RULES, tables=WEB_TABLES, **kw)


def test_equity_matches_a_hand_calculation():
    """Vốn 10.000, rủi ro 2 % = 200. Lỗ mỗi coin khi chạm SL ở giá 1.000, SL 980, đủ chi phí:
    20 + 0,2 + 0,98 + 0,0005×(1000,2 + 979,02) + 0,001×1000,2 = 23,16981 → 8,631 coin."""
    t = trade(0, price=1000.0, stop=D(980), entry_raw=1000.0, entry_fill=1000.0, exit_raw=1050.0,
              exit_fill=1050.0)
    e = money([t], costs=COSTS)
    assert e.final == pytest.approx(1 + 8.631 * 50 / 10_000)
    assert (e.refused, e.drawdown, e.losing_streak) == (0, 0, 0)


def test_drawdown_counts_open_profit_given_back():
    t = trade(0, price=1000.0, stop=D(980), entry_raw=1000.0, entry_fill=1000.0, exit_raw=1000.0,
              exit_fill=1000.0, closes=(1100.0, 1000.0))
    e = money([t])
    peak = 1 + 8.631 * 100 / 10_000
    assert e.drawdown == pytest.approx(1 - 1 / peak) and e.realized_drawdown == 0
    # Đang giữ thì mới trả phí một chiều: 8,631 × 1 / 2.
    e = money([replace(t, fees=1.0, closes=(1000.0,), exit_fill=1001.0)])
    assert e.drawdown == pytest.approx(8.631 * 0.5 / 10_000)


def test_losses_past_the_daily_and_weekly_stops_are_counted():
    """Mỗi lệnh lỗ khoảng 1,7 %: lệnh thứ tư trong ngày vào khi đã lỗ quá 5 %."""
    monday = minute_of(datetime(2026, 12, 7, tzinfo=UTC))
    lose = [trade(-1, monday + 100 * i, price=1000.0, stop=D(980), entry_fill=1000.0,
                  exit_fill=980.0) for i in range(4)]
    e = money(lose)
    assert (e.past_daily_stop, e.past_weekly_stop, e.losing_streak) == (1, 0, 4)
    later = [replace(t, entry=t.entry + DAY * i, exit=t.exit + DAY * i)
             for i in range(5) for t in lose[:2]]
    e = money(later)
    assert (e.past_daily_stop, e.past_weekly_stop) == (0, 3)
    assert e.realized_drawdown == pytest.approx(1 - e.final)


def test_an_order_too_small_for_the_exchange_is_skipped():
    t = trade(5, price=100_000.0, stop=D(90_000))
    assert money([t], capital=100.0) == stats.Equity(1, 0, 0, 0, 1, 0, 0)


B0, C0 = cli.B_FROM, cli.C_FROM


def many(b=0.5, c=0.5, a=0.5, n=150):
    """``n`` lệnh mỗi đoạn, trung bình đúng như đặt, trải đều nhiều tháng."""
    return [trade(mean + (1 if i % 2 else -1), start + i * 3 * DAY)
            for start, mean in ((B0 - 700 * DAY, a), (B0, b), (C0, c)) for i in range(n)]


def judged(trades, doubled=None, dd=None):
    return stats.verdict(trades, trades if doubled is None else doubled, cli.segment,
                         {"2": .4, "1": .25} if dd is None else dd)


def test_all_five_conditions_pass():  # 6-C16
    v = judged(many())
    assert v["passed"] and v["usable_risk_percent"] == ["1"]
    assert v["parts"] == {"B": pytest.approx(.5), "C": pytest.approx(.5)}


def test_four_hundred_trades_are_enough():
    assert judged(many(n=134)[2:])["checks"]["1_enough_trades"]
    assert not judged(many(n=134)[3:])["checks"]["1_enough_trades"]


@pytest.mark.parametrize("kw,failed", [
    ({"trades": many(n=133)}, "1_enough_trades"),
    ({"trades": many(.05, .05, .05)}, "2_mean_above_zero"),
    ({"trades": many(b=-.01, a=1)}, "3_both_recent_parts"),
    ({"trades": many(c=-.01, a=1)}, "3_both_recent_parts"),
    ({"trades": many(), "doubled": [trade(-.01)]}, "4_double_slippage"),
    ({"trades": many(), "doubled": []}, "4_double_slippage"),
    ({"trades": many(), "dd": {"2": .5, "1": .301}}, "5_drawdown"),
])
def test_each_condition_can_fail_alone(kw, failed):
    v = judged(**kw)
    assert [k for k, ok in v["checks"].items() if not ok] == [failed] and not v["passed"]


def test_a_mean_that_leans_on_one_month_fails():
    """Khoảng tin cậy thường vẫn trên 0, nhưng gộp theo tháng thì không."""
    lucky = [trade(.6 + i % 2, B0) for i in range(120)]
    rest = [trade(-.1 + (1 if i % 2 else -1), C0 + i * DAY // 2) for i in range(300)]
    v = judged([*lucky, *rest])
    assert v["mean_ci"][0] > 0 > v["month_ci"][0] and not v["checks"]["2_mean_above_zero"]


def test_no_trades_never_passes():
    v = judged([], dd={"2": 0.0})
    assert not v["passed"] and [k for k, ok in v["checks"].items() if ok] == ["5_drawdown"]


def test_segments_split_at_the_agreed_dates():
    assert [cli.segment(trade(0, x)) for x in (B0 - 1, B0, C0 - 1, C0)] == ["A", "B", "B", "C"]
    assert time_of(B0) == datetime(2022, 1, 1, tzinfo=UTC)
    assert time_of(C0) == datetime(2024, 12, 1, tzinfo=UTC)


# --- cả lệnh ct-backtest --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    """Bốn tháng giá ngẫu nhiên của hai cặp, đúng dạng file của kho Binance."""
    d = tmp_path_factory.mktemp("kho")
    months = [datetime(2026, m, 1, tzinfo=UTC) for m in (1, 2, 3, 4, 5)]
    for s, price, tick in ((BTC, 50_000.0, 1), (ETH, 2_000.0, 2)):
        rng = random.Random(s)
        for a, b in zip(months, months[1:], strict=False):
            rows, first, last = [], minute_of(a), minute_of(b)
            for t in range(first, last):
                o = price
                price = round(o * (1 + rng.gauss(0, 0.0006)), tick)
                h, lo = max(o, price), min(o, price)
                rows.append(f"{t * 60_000},{o},{h},{lo},{price},1.5,0")
            put(d, f"{s}-1m-{a:%Y-%m}", rows, header=None if a.month == 1 else HEADER)
            put(d, f"{s}-fundingRate-{a:%Y-%m}",
                [f"{t * 60_000 + 7},8,0.0001" for t in range(first, last, 480)],
                header="calc_time,h,r")
    return d


@pytest.fixture(scope="module")
def report(archive):
    out = archive / "kq.json"
    events = archive / "tin.json"
    events.write_text(json.dumps([["FOMC", "2026-04-01T18:00:00+00:00"]]))
    argv = [str(archive), "--out", str(out), "--draft", "--events", str(events)]
    assert cli.main(argv) == 0
    with pytest.raises(SystemExit, match="không ghi đè"):
        cli.main(argv)
    return json.loads(out.read_text())


def test_report_adds_up(report):
    n = report["all"]["n"]
    assert n == len(report["trades"]) > 5 and report["commit"] == "draft"
    assert n + sum(report["skipped"].values()) == report["signals"]
    for k in ("segments", "years", "symbols", "sides", "segment_sides"):
        assert sum(x["n"] for x in report[k].values()) == n
    c = report["costs_r"]
    assert report["all"]["gross"] - sum(c.values()) == pytest.approx(report["all"]["mean"])
    # Trượt giá gấp đôi mất thêm đúng một lần trượt giá (phí đổi theo rất ít).
    twice = report["verdict"]["double_slippage"]
    assert twice == pytest.approx(report["all"]["mean"] - c["slippage"], abs=1e-3)
    assert c["slippage"] > 0.01
    assert report["data"][BTC]["missing"] == 0 and report["files"] == 16
    assert report["news"]["events"] == 1 and report["data"][ETH]["funding_gaps"] == 0
    assert not report["verdict"]["passed"]  # quá ít lệnh


def test_the_general_path_equals_the_real_strategy(report):
    """Bộ số gốc chạy qua đường của các bộ lân cận phải ra y hệt."""
    v = report["report_only"]["variants"]
    assert v["20/10 SL 2"] == report["all"] and len(v) == 5
    assert v["55/20 SL 2"] != v["20/10 SL 2"]


def test_random_entries_are_repeatable_and_reported(report):
    r = report["report_only"]["random"]
    assert r["runs"] == cli.RANDOM_RUNS and r["p05"] < r["mean"] < r["p95"]
    assert 0 <= r["beaten"] <= 1


def test_random_entries_keep_the_rate_and_the_long_share(archive):
    results = {BTC: cli.prepare((str(archive), BTC))[1]}
    good = [r for r in results[BTC] if r.status is SourceStatus.HEALTHY]
    signals = [r.signal for r in good if r.signal]
    seen = []

    class Spy:
        def run(self, picks, outcome):
            seen.append(picks)
            return cli.Run([], Counter(), Counter())
    assert cli.random_means(Spy(), results, runs=400) == []
    n = sum(map(len, seen))
    assert n / 400 == pytest.approx(len(signals), rel=.06)
    share = sum(p.side is LONG for picks in seen for p in picks) / n
    assert share == pytest.approx(signals.count(LONG) / len(signals), abs=.05)
    assert 0 < share < 1


def test_proposals_come_from_the_live_strategy(archive):
    m, results = cli.prepare((str(archive), BTC))
    assert [r.status for r in results[:499]] == [SourceStatus.INVALID] * 499
    assert all(r.status is SourceStatus.HEALTHY for r in results[499:])
    assert all(r.computed_at == r.as_of + timedelta(minutes=1) for r in results)
    base = [r.proposal for r in results if r.proposal]
    assert base and all(p.strategy == "breakout-1" for p in base)
    same = cli.channel(m.bars, results, 20, D(2))
    keys = ("side", "level", "stop", "bar_close", "max_drift", "expires_at")
    assert [[getattr(p, k) for k in keys] for p in same] == \
        [[getattr(p, k) for k in keys] for p in base]


def test_prices_and_funding_must_cover_the_same_time(archive, tmp_path):
    for f in archive.glob("BTCUSDT-*.zip"):
        if f.name != "BTCUSDT-fundingRate-2026-04.zip":
            (tmp_path / f.name).write_bytes(f.read_bytes())
    with pytest.raises(DataError, match="không phủ"):
        cli.prepare((str(tmp_path), BTC))


def test_general_trailing_rule_equals_the_live_one():
    bars = world({60 * i: 103 + i % 5 for i in range(1, 90)}, days=6).bars
    for side, stop in ((LONG, D(90)), (SHORT, D(120)), (LONG, D(200))):
        for i in range(1, len(bars) + 1):
            assert cli.trailing(10)(side, stop, bars[:i]) == trail(side, stop, bars[:i])
    assert cli.trailing(10)(LONG, D(90), bars[:12] + bars[13:20]) == D(90)
    assert cli.trailing(3)(LONG, D(90), bars[:12]) == min(c.low for c in bars[9:12])


def test_news_exits_only_count_the_first_fifteen_minutes():
    ts = [trade(-1, hold=60), trade(-1, hold=74), trade(-1, hold=75), trade(1, hold=59),
          trade(-1, hold=60, reason="END")]
    assert cli.news_exits(ts, [("CPI", T + 60)])["exits"]["n"] == 2
    assert cli.news_exits(ts, []) == {}


def test_official_run_needs_committed_code(tmp_path, monkeypatch):
    class Out:
        stdout = " M backend/x.py\n"
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: Out)
    with pytest.raises(SystemExit, match="chưa commit"):
        cli.main([str(tmp_path), "--out", str(tmp_path / "a.json")])
    Out.stdout = ""
    assert cli.code_commit(draft=False) == ""


def test_exchange_filters_and_costs_are_the_approved_ones():
    assert cli.RULES[BTC].tick_size == D("0.10") and cli.RULES[ETH].tick_size == D("0.01")
    assert all(r.problem is None for r in cli.RULES.values())
    assert (COSTS.taker_fee, COSTS.entry_slippage, COSTS.stop_slippage) == (
        D("0.0005"), D("0.0002"), D("0.001"))
