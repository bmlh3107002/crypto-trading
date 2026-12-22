"""GĐ3 — REG-01: ADX, luật gán nhãn, trạng thái thị trường."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import timedelta

import pytest

from crypto_trading.analysts import regime
from crypto_trading.analysts.indicators import adx
from crypto_trading.analysts.regime import (
    BASELINE,
    MAX_RUN,
    SCAN,
    VERSION,
    WINDOW,
    analyze,
    classify,
    directions,
    last_run,
    regime_handler,
)
from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.contracts.candle import CandleFlag
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import JobRunner, JobState
from crypto_trading.orchestrator.replay import replay
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from tests.test_candles import S, row
from tests.test_technical import NOW, SEC, H, T
from tests.test_technical import candle as any_candle

MIN = timedelta(minutes=1)


def run(rows, now=NOW) -> AnalystOutput:
    return analyze(rows, symbol="BTCUSDT", now=now)


def candle(i, close, *, n=WINDOW, spread=1):
    return any_candle(i, close, n=n, spread=spread)


def bars(steps, *, start=5000.0, spread=1.0, n=WINDOW):
    """``steps(i)``: thay đổi giá đóng ở nến ``i``."""
    out, price = [], start
    for i in range(n):
        price = round(price + steps(i), 2)
        out.append(candle(i, price, n=n, spread=spread(i) if callable(spread) else spread))
    return out


def zigzag(i):
    return 1 if i % 2 else -1


def walk():
    rng = random.Random(5)
    moves = [rng.gauss(0, 3) for _ in range(WINDOW)]
    widths = [round(rng.uniform(1, 3), 2) for _ in range(WINDOW)]
    return bars(moves.__getitem__, spread=widths.__getitem__)


# --- ADX -----------------------------------------------------------------------------------------

def test_adx_by_hand():
    h, lo, c = [10, 12, 13, 12, 15], [8, 9, 11, 8, 10], [9, 11, 12, 9, 14]
    # TR 3 2 4 6; +DM 2 1 0 3; −DM 0 0 3 0. Làm mượt n = 2:
    #   TR 2,5 3,25 4,625; +DM 1,5 0,75 1,875; −DM 0 1,5 0,75
    # DX 100; 100·0,75/2,25 = 33,33; 100·1,125/2,625 = 42,86
    # ADX (100 + 33,33)/2 = 66,67; rồi (66,67 + 42,86)/2
    a, p, m = adx(h, lo, c, 2)
    assert a[:3] == [None] * 3 and p[:2] == m[:2] == [None] * 2
    assert a[3:] == pytest.approx([200 / 3, (200 / 3 + 300 / 7) / 2])
    assert p[2:] == pytest.approx([60, 100 * 0.75 / 3.25, 100 * 1.875 / 4.625])
    assert m[2:] == pytest.approx([0, 100 * 1.5 / 3.25, 100 * 0.75 / 4.625])


def test_adx_equal_moves_and_flat_prices_have_no_direction():
    # Nới đều hai phía: không bên nào hơn → cả hai DM = 0.
    a, p, m = adx([10, 11, 12, 13, 14], [9, 8, 7, 6, 5], [9.5] * 5, 2)
    assert a[3:] == [0, 0] and p[2:] == m[2:] == [0, 0, 0]
    assert adx([5] * 5, [5] * 5, [5] * 5, 2)[0][3:] == [0, 0]  # TR = 0: không chia cho 0


def test_adx_too_short():
    assert adx([1, 2], [1, 2], [1, 2], 2) == ([None] * 2,) * 3
    a, p, _ = adx([1, 2, 3], [1, 2, 3], [1, 2, 3], 2)
    assert a == [None] * 3 and p[2] == 100


# --- luật gán nhãn -------------------------------------------------------------------------------

@pytest.mark.parametrize("adxs,want", [
    ([24.9], "RANGE"), ([25], "TREND"),
    ([25, 20.1], "TREND"), ([25, 20], "RANGE"),
    ([25, 20, 24.9], "RANGE"),  # đã ra thì phải lên lại 25
    ([25, 21, 24, 21], "TREND")])
def test_trend_enters_at_25_and_leaves_at_20(adxs, want):
    assert classify(adxs, [1.0] * len(adxs))[-1] == want


@pytest.mark.parametrize("ratios,want", [
    ([1.99], "TREND"), ([2.0], "HIGH_VOL"), ([2.0, 1.8], "HIGH_VOL"), ([2.0, 1.79], "TREND"),
    ([2.0, 1.79, 1.99], "TREND")])
def test_high_volatility_wins_enters_at_2_and_leaves_below_1_8(ratios, want):
    assert classify([30] * len(ratios), ratios)[-1] == want


def test_trend_is_remembered_while_volatility_is_high_or_unknown():
    assert classify([30, 22, 22], [1, 3, 1]) == ["TREND", "HIGH_VOL", "TREND"]
    assert classify([None, 30, 22], [None, None, 1]) == [None, None, "TREND"]
    assert classify([None], [1.0]) == [None]


@pytest.mark.parametrize("pairs,want", [
    ([(30, 20)], "UP"), ([(20, 30)], "DOWN"),  # DX đúng 20
    ([(29.99, 20)], None), ([(25, 25)], None), ([(0, 0)], None),
    ([(30, 20), (20.1, 20)], "UP"),  # đã rõ thì giữ tới khi cắt nhau
    ([(30, 20), (20, 20)], None), ([(30, 20), (20, 20.1)], None),
    ([(30, 20), (20, 20.1), (20.1, 20)], None),  # cắt đi cắt lại: phải rõ lại từ đầu
    ([(30, 20), (20, 30)], "DOWN"), ([(None, None), (30, 20)], "UP")])
def test_direction_needs_a_clear_gap_and_ends_when_the_lines_cross(pairs, want):
    assert directions(*zip(*pairs, strict=True))[-1] == want


def test_last_run():
    assert [last_run(x) for x in ("a", "ab", "abb", "bbb", "bab")] == [1, 1, 2, 3, 1]


# --- kết quả -------------------------------------------------------------------------------------

def test_window_is_exactly_what_the_first_label_needs():
    assert WINDOW == 14 + BASELINE - 1 + SCAN == 753 and MAX_RUN == 168 < SCAN


#: ADX 24,89 nằm trong vùng đệm: nhãn vẫn là TREND vì trước đó đã vượt 25.
REFERENCE = {
    "close": 4919.13, "regime": "TREND", "direction": "DOWN", "near_threshold": True,
    "bars_in_regime": 68, "regime_since": "2026-12-19T14:00:00+00:00", "previous_regime": "RANGE",
    "bars_in_direction": 68, "direction_since": "2026-12-19T14:00:00+00:00", "adx14": 24.89,
    "plus_di": 18.4, "minus_di": 28.92, "atr14": 4.5309, "atr_pct": 0.0921, "vol_ratio": 0.958}


def test_reference_result():
    """Đối chiếu với cách tính độc lập bằng pandas (2026-12-22). Test này đỏ vì đổi công thức hay
    ngưỡng → phải tăng ``VERSION``, không chỉ sửa số ở đây."""
    o = run(walk())
    assert VERSION == "regime-2"
    assert o.features == REFERENCE
    assert (o.status, o.data_quality, o.quality_flags) == (SourceStatus.HEALTHY, 1.0, ())
    assert o.as_of == T and o.expires_at == T + H + 2 * MIN
    assert o.input["bars"] == WINDOW


@pytest.mark.parametrize("sign,way", [(1, "UP"), (-1, "DOWN")])
def test_steady_move_is_a_trend_with_a_direction(sign, way):
    o = run(bars(lambda i: sign * 2 if i > WINDOW - 60 else zigzag(i)))
    f = o.features
    assert (f["regime"], f["direction"]) == ("TREND", way)
    assert (f["plus_di"] > f["minus_di"]) == (way == "UP")
    assert f["previous_regime"] == "RANGE" and 40 < f["bars_in_regime"] < 60
    assert o.drivers == ("REGIME_TREND", f"DIRECTION_{way}") and o.risk_flags == ()


def test_back_and_forth_is_a_range_without_direction():
    o = run(bars(zigzag))
    f = o.features
    assert (f["regime"], f["direction"], f["adx14"] < 20) == ("RANGE", None, True)
    assert f["bars_in_direction"] is None and f["direction_since"] is None
    assert o.drivers == ("REGIME_RANGE",)


def test_state_older_than_a_week_has_no_start():
    f = run(bars(zigzag)).features
    assert (f["bars_in_regime"], f["regime_since"], f["previous_regime"]) == (MAX_RUN, None, None)
    f = run(bars(lambda i: 2)).features
    assert (f["bars_in_direction"], f["direction_since"], f["direction"]) == (MAX_RUN, None, "UP")


@pytest.mark.parametrize("run_length,known", [(MAX_RUN - 1, True), (MAX_RUN, False)])
def test_start_is_known_only_inside_the_last_week(monkeypatch, run_length, known):
    monkeypatch.setattr(regime, "classify", lambda a, v: [
        "TREND" if i < WINDOW - run_length else "RANGE" for i in range(WINDOW)])
    rows = walk()
    f = run(rows).features
    assert f["bars_in_regime"] == run_length
    assert f["regime_since"] == (rows[-run_length].close_time.isoformat() if known else None)
    assert f["previous_regime"] == ("TREND" if known else None)


def test_direction_can_be_newer_than_the_trend():
    # Lên mạnh rồi quay đầu xuống ngay: ADX chưa kịp tụt dưới 20 nên nhãn vẫn là xu hướng.
    rows = bars(lambda i: zigzag(i) if i < WINDOW - 60 else 2 if i < WINDOW - 8 else -5,
                spread=3)
    f = run(rows).features
    assert (f["regime"], f["direction"]) == ("TREND", "DOWN")
    assert f["bars_in_direction"] < 8 < f["bars_in_regime"]
    assert f["direction_since"] > f["regime_since"]
    assert f["direction_since"] == (T - (f["bars_in_direction"] - 1) * H).isoformat()


def test_fresh_change_is_reported_and_dated_at_the_last_close(monkeypatch):
    rows = walk()
    def changed(ago):
        monkeypatch.setattr(regime, "classify", lambda a, v: [
            "RANGE" if i < WINDOW - ago else "TREND" for i in range(WINDOW)])
        return run(rows)
    new = changed(1)
    assert "REGIME_CHANGED" in new.drivers and new.features["regime_since"] == T.isoformat()
    assert new.features["previous_regime"] == "RANGE"
    old = changed(2)
    assert "REGIME_CHANGED" not in old.drivers
    assert old.features["regime_since"] == (T - H).isoformat()


def test_high_volatility_has_a_risk_flag_and_no_direction():
    o = run(bars(zigzag, spread=lambda i: 5 if i > WINDOW - 30 else 1))
    f = o.features
    assert (f["regime"], f["direction"], f["previous_regime"]) == ("HIGH_VOL", None, "RANGE")
    assert f["vol_ratio"] >= 2 and o.risk_flags == ("HIGH_VOLATILITY",)
    assert o.quality_flags == ()  # biến động cao là thật, không phải dữ liệu xấu


@pytest.mark.parametrize("adx14,ratio,near", [
    (20, 1.0, False), (20.01, 1.0, True), (24.99, 1.0, True), (25, 1.0, False),
    (30, 1.79, False), (30, 1.8, True), (30, 2.19, True), (30, 2.2, False)])
def test_near_threshold(monkeypatch, adx14, ratio, near):
    monkeypatch.setattr(regime, "adx", lambda *a: tuple([v] * WINDOW for v in (adx14, 30, 20)))
    monkeypatch.setattr(regime, "atr", lambda *a: [1.0] * (WINDOW - 1) + [ratio])
    o = run(walk())
    assert (o.features["near_threshold"], "NEAR_THRESHOLD" in o.drivers) == (near, near)


def test_trend_with_both_sides_close_says_unclear(monkeypatch):
    # Số thật của BTC lúc 17:00 giờ VN 22/12/2026: ADX 25,24 nhưng +DI 24,9 và −DI 23,77.
    monkeypatch.setattr(regime, "adx", lambda *a: tuple(
        [v] * WINDOW for v in (25.24, 24.9, 23.77)))
    o = run(walk())
    f = o.features
    assert (f["regime"], f["direction"], f["direction_since"], f["bars_in_direction"]) == (
        "TREND", None, None, None)
    assert o.drivers == ("REGIME_TREND", "DIRECTION_UNCLEAR")


def test_baseline_is_the_last_500_atrs(monkeypatch):
    # 250 giá trị 1 rồi 250 giá trị 3 trong đúng 500 số cuối → trung vị 2; lệch một nến là khác.
    atrs = [None] * 14 + [9.0] * (WINDOW - 514) + [1.0] * 250 + [3.0] * 250
    monkeypatch.setattr(regime, "atr", lambda *a: atrs)
    assert run(walk()).features["vol_ratio"] == 1.5


# --- không nhìn trước, đúng cửa sổ ---------------------------------------------------------------

def test_only_the_last_window_counts():
    rows = bars(lambda i: 2 * math.sin(i / 9), n=WINDOW + 40)
    a, b = run(rows), run(rows[40:])
    assert a == b and a.input["bars"] == WINDOW


def test_label_of_each_candle_uses_only_candles_up_to_it():
    adxs, ratios = [18, 26, 22, 19, 23, 30], [1, 1, 2.1, 1.9, 1.7, 1]
    full = classify(adxs, ratios)
    assert [classify(adxs[:i], ratios[:i])[-1] for i in range(1, 7)] == full


# --- dữ liệu hỏng: không có đặc trưng nào --------------------------------------------------------

def broken(name):
    rows = walk()
    if name == "gap":
        return [candle(0, 5000, n=WINDOW + 1), *rows[:200], *rows[201:]], NOW
    if name == "frozen":
        for i in range(100, 104):
            rows[i] = candle(i, 5000)
    return {"none": [], "short": rows[1:]}.get(name, rows), \
        T + H + 2 * MIN if name == "stale" else NOW


@pytest.mark.parametrize("name,code,status", [
    ("none", "NO_CANDLES", SourceStatus.MISSING), ("stale", "STALE_INPUT", SourceStatus.STALE),
    ("short", "INSUFFICIENT_HISTORY", SourceStatus.INVALID),
    ("gap", "MISSING_CANDLES", SourceStatus.INVALID),
    ("frozen", "FROZEN_PRICE", SourceStatus.INVALID)])
def test_bad_input_gives_no_features(name, code, status):
    rows, now = broken(name)
    o = run(rows, now)
    assert (o.drivers, o.status, o.features, o.data_quality, o.risk_flags) == (
        (code,), status, {}, 0, ())
    assert not o.usable_at(now)


def test_result_is_kept_until_the_next_candle_is_really_late():
    assert run(walk(), T + H + 2 * MIN - SEC).status is SourceStatus.HEALTHY


def test_wick_and_zero_volume_lower_quality_but_keep_the_result():
    rows = walk()
    rows[-3] = candle(WINDOW - 3, float(rows[-3].close), spread=40)
    rows[100] = rows[100].model_copy(update={"flags": frozenset({CandleFlag.ZERO_VOLUME})})
    o = run(rows)
    assert (o.quality_flags, o.data_quality) == (("EXTREME_BAR", "ZERO_VOLUME"), 0.5)
    assert o.status is SourceStatus.HEALTHY


# --- chạy qua bộ điều phối, kho thật -------------------------------------------------------------

@pytest.fixture
def world(pg_repo):
    store = CandleStore(pg_repo)

    def rows(lo, hi):
        return [row(T - k * H, close=f"{100.2 + (k % 7) / 10:.1f}") for k in range(hi, lo - 1, -1)]
    store.ingest(S, rows(2, WINDOW + 5), server_time=T - H, ingested_at=T - H + 30 * SEC,
                 backfill=True)
    store.ingest(S, rows(1, 1), server_time=T, ingested_at=T + 20 * SEC, backfill=False)
    return pg_repo, store


def tick(repo, now):
    events, jobs = EventLogStore(repo), JobLogStore(repo)
    runner = JobRunner(jobs, events, build_handlers(repo), clock=lambda: now)
    EventScanner(events, runner, clock=lambda: now).run_once()
    runner.run_once()
    return [r for r in jobs.latest([e.event_id for e in events.read(
        as_of=now, since=now - timedelta(days=2))]).values() if r.job_type == "REGIME"]


def test_new_h1_candle_runs_once_and_replays_identically(world):
    repo, _ = world
    (r,) = tick(repo, NOW)
    assert (r.version, r.state) == (VERSION, JobState.SUCCEEDED)
    o = AnalystOutput.model_validate(r.result)
    assert (o.symbol, o.timeframe, o.as_of, o.computed_at) == ("BTCUSDT", Timeframe.H1, T, NOW)
    assert o.usable_at(NOW) and o.input["bars"] == WINDOW
    assert tick(repo, NOW + MIN) == [r]
    rep = replay(repo, build_handlers(repo), now=NOW + H)
    assert (rep.jobs, rep.problems) == (4, [])  # TECHNICAL, REGIME, EVENT, NEWS


def test_later_data_never_changes_a_past_result(world):
    repo, store = world
    before = tick(repo, NOW)[0].result
    store.ingest(S, [row(T - 2 * H, close="100.9"), row(T)], server_time=T + H,
                 ingested_at=T + H + 20 * SEC, backfill=False)
    h = regime_handler(store)
    (e,) = EventLogStore(repo).read(as_of=NOW, since=NOW - H)
    assert h.run(e, NOW) == before
    later = h.run(e, T + H + 30 * SEC)
    assert later["input"]["revised"] == 1 and later["as_of"] > before["as_of"]


@pytest.mark.parametrize("subject", ["MAINNET:BTCUSDT:4h", "TESTNET:BTCUSDT:1h", "MAINNET:X:1h"])
def test_other_candles_are_ignored(world, subject):
    repo, store = world
    h = regime_handler(store)
    tick(repo, NOW)
    (e,) = EventLogStore(repo).read(as_of=NOW, since=NOW - H)
    assert h.wants(e) and not h.wants(replace(e, subject=subject))
    assert not h.wants(replace(e, event_type=EventType.METRIC_UPDATED))


def test_catching_up_after_downtime_runs_only_once(world):
    repo, store = world
    store.ingest(S, [row(T), row(T + H)], server_time=T + 2 * H, ingested_at=T + 2 * H + 20 * SEC,
                 backfill=False)
    (r,) = tick(repo, T + 2 * H + 30 * SEC)
    assert r.result["as_of"] == (T + 2 * H).isoformat().replace("+00:00", "Z")
