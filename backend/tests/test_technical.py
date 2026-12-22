"""GĐ3 — ANA-01, TEC-01..04: chỉ báo, cổng chất lượng, phân tích kỹ thuật, khung lớn."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from crypto_trading.analysts import technical
from crypto_trading.analysts.indicators import atr, ema, rsi, true_range
from crypto_trading.analysts.technical import (
    VERSION,
    WINDOW,
    Swing,
    alignment,
    analyze,
    cluster_levels,
    find_swings,
    structure,
    technical_handler,
)
from crypto_trading.common.enums import SourceStatus, Timeframe
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.contracts.candle import DELTAS, Candle, CandleFlag
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.jobs import JobRunner, JobState
from crypto_trading.orchestrator.replay import replay
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from tests.test_candles import S, row

H, SEC = timedelta(hours=1), timedelta(seconds=1)
T = datetime(2026, 12, 22, 9, tzinfo=UTC)  # giờ đóng của nến cuối
NOW = T + 22 * SEC


# --- chỉ báo: giá trị tính tay -------------------------------------------------------------------

def test_ema_by_hand():
    # SMA(1,2,3) = 2; α = 0,5 → 4·0,5 + 2·0,5 = 3; 8·0,5 + 3·0,5 = 5,5
    assert ema([1, 2, 3, 4, 8], 3) == [None, None, 2, 3, 5.5]
    assert ema([1, 2], 3) == [None, None]


def test_rsi_by_hand():
    # Đổi: +2, −1 → lãi 1, lỗ 0,5 → 66,67; rồi +3: lãi (1+3)/2 = 2, lỗ 0,25 → 88,89
    got = rsi([10, 12, 11, 14], 2)
    assert got[:2] == [None, None]
    assert got[2] == pytest.approx(200 / 3) and got[3] == pytest.approx(800 / 9)
    assert rsi([1, 2, 3], 2)[-1] == 100 and rsi([3, 2, 1], 2)[-1] == 0
    assert rsi([5, 5, 5], 2)[-1] == 50  # đứng yên: không quá mua, không quá bán


def test_atr_by_hand_includes_gaps():
    h, lo, c = [10, 15, 14, 13], [7, 13, 12, 9], [9, 14, 13, 10]
    # TR: 3; max(2, 15−9, 13−9) = 6; 2; max(4, 0, 13−9) = 4. TR đầu chưa có giá đóng trước → bỏ.
    assert true_range(h, lo, c) == [3, 6, 2, 4]
    assert atr(h, lo, c, 2) == [None, None, 4, 4]


# --- nến giả -------------------------------------------------------------------------------------

def candle(i: int, close: float, *, n: int = WINDOW, spread: float = 1, **over) -> Candle:
    """Nến thứ ``i`` của ``n`` nến; nến cuối đóng lúc ``T``."""
    at = T - (n - i) * H
    v = {"env": "MAINNET", "symbol": "BTCUSDT", "timeframe": "1h", "open_time": at, "revision": 0,
         "open": str(close), "high": str(close + spread), "low": str(close - spread),
         "close": str(close), "volume": "5", "quote_volume": "500", "trades": 9,
         "taker_buy_volume": "1", "taker_buy_quote_volume": "100", "ingested_at": at + H,
         "available_at": at + H}
    return Candle.model_validate(v | over)


def wave(n: int = WINDOW, slope: float = 0.0) -> list[Candle]:
    return [candle(i, round(1000 + slope * i + 10 * math.sin(i / 5), 2), n=n) for i in range(n)]


def walk() -> list[Candle]:
    """Giá đi ngẫu nhiên nhưng cố định, biên độ tăng dần."""
    rng, price, out = random.Random(11), 1000.0, []
    for i in range(WINDOW):
        price = round(price + rng.gauss(0, 2 + i / 250), 2)
        out.append(candle(i, price, spread=round(rng.uniform(1, 3), 2)))
    return out


def big(tf: Timeframe, step: float, *, end: datetime, n: int = WINDOW) -> list[Candle]:
    """Nến khung lớn đi đều ``step`` mỗi nến, nến cuối đóng lúc ``end``."""
    out = []
    for i in range(n):
        at = end - (n - i) * DELTAS[tf]
        out.append(candle(i, 5000 + step * i, timeframe=tf, open_time=at,
                          ingested_at=at + DELTAS[tf], available_at=at + DELTAS[tf]))
    return out


H4_END, D1_END = T - H, T - 9 * H  # 08:00 và 00:00: nến gần nhất đã đóng lúc 09:00
UP = {Timeframe.H4: big(Timeframe.H4, 1, end=H4_END),
      Timeframe.D1: big(Timeframe.D1, 1, end=D1_END)}


def run(rows, now=NOW, higher=UP) -> AnalystOutput:
    return analyze(rows, higher, symbol="BTCUSDT", now=now)


# --- kết quả -------------------------------------------------------------------------------------

@pytest.mark.parametrize("slope,trend,shape", [
    (0.8, "UP", "BULLISH"), (-0.8, "DOWN", "BEARISH")])
def test_trend_and_structure(slope, trend, shape):
    # Sóng cách nhau ~31 nến; kết thúc cùng pha với chiều dốc để giá nằm đúng phía EMA.
    rows = wave(slope=slope)
    o = run(rows)
    f = o.features
    assert (f["trend"], f["structure"]) == (trend, shape)
    assert o.drivers[:2] == (f"TREND_{trend}", f"STRUCTURE_{shape}")
    assert (o.status, o.data_quality, o.quality_flags) == (SourceStatus.HEALTHY, 1.0, ())
    assert o.as_of == T and o.expires_at == T + H + timedelta(minutes=2)
    assert f["atr_pct"] == pytest.approx(f["atr14"] / f["close"] * 100, abs=1e-3)


def test_reference_result():
    """Chỉ báo đối chiếu với cách tính độc lập bằng pandas (2026-12-22). Test này đỏ vì đổi công
    thức hay ngưỡng → phải tăng ``VERSION``, không chỉ sửa số ở đây."""
    o = run(walk())
    f = o.features
    assert VERSION == "technical-2"
    assert {k: f[k] for k in ("close", "ema20", "ema50", "ema50_slope_atr", "rsi14", "atr14",
                              "atr_pct", "vol_ratio", "trend", "structure")} == {
        "close": 1023.27, "ema20": 1030.1338, "ema50": 1030.0493, "ema50_slope_atr": -0.037,
        "rsi14": 39.14, "atr14": 5.0662, "atr_pct": 0.4951, "vol_ratio": 1.019,
        "trend": "FLAT", "structure": "MIXED"}
    assert f["support"] == {"low": 1017.77, "high": 1022.28, "touches": 11, "distance_atr": 0.2}
    assert f["resistance"] == {"low": 1029.23, "high": 1034.29, "touches": 9,
                               "distance_atr": 1.18}
    assert [(x["kind"], round(x["price"], 2)) for x in f["swings"]] == [
        ("LOW", 1019.0), ("HIGH", 1037.6), ("LOW", 1025.36), ("HIGH", 1039.79),
        ("LOW", 1025.73), ("HIGH", 1039.32)]


def test_price_on_the_wrong_side_of_ema_is_flat():
    rows = wave(slope=0.8)
    rows[-1] = candle(WINDOW - 1, 1300, spread=1)  # rơi thủng EMA50, EMA20 vẫn trên EMA50
    f = run(rows).features
    assert f["ema20"] > f["ema50"] > f["close"] and f["trend"] == "FLAT"


def test_price_on_the_wrong_side_of_ema_is_flat_when_falling():
    rows = wave(slope=-0.8)
    rows[-1] = candle(WINDOW - 1, 700, spread=1)
    f = run(rows).features
    assert f["ema20"] < f["ema50"] < f["close"] and f["trend"] == "FLAT"


def test_slope_below_a_tenth_of_atr_is_flat():
    # Đi lên đều 0,01 mỗi nến, ATR ≈ 2: EMA đúng thứ tự nhưng độ dốc 10 nến chỉ ≈ 0,05 ATR.
    f = run([candle(i, round(1000 + i / 100, 2)) for i in range(WINDOW)]).features
    assert f["close"] > f["ema20"] > f["ema50"] and 0 < f["ema50_slope_atr"] < 0.1
    assert f["trend"] == "FLAT"


def test_rsi_drivers():
    up = [candle(i, 1000 + i) for i in range(WINDOW)]
    down = [candle(i, 2000 - i) for i in range(WINDOW)]
    assert "RSI_OVERBOUGHT" in run(up).drivers and "RSI_OVERSOLD" in run(down).drivers
    assert not any(d.startswith("RSI") for d in run(wave()).drivers)


def test_high_volatility_flag():
    rows = wave()
    for i in range(WINDOW - 30, WINDOW):
        rows[i] = candle(i, float(rows[i].close), spread=3.5)
    o = run(rows)
    assert 2 <= o.features["vol_ratio"] < 3 and o.risk_flags == ("HIGH_VOLATILITY",)
    assert o.quality_flags == ()  # biến động cao là thật, không phải dữ liệu xấu


@pytest.mark.parametrize("age,flag", [(23, True), (24, False)])
def test_extreme_bar_flagged_only_when_recent(age, flag):
    rows = wave()
    i = WINDOW - 1 - age
    rows[i] = candle(i, float(rows[i].close), spread=8)  # biên độ 16 = 8 lần trung vị
    o = run(rows)
    assert (o.quality_flags, o.data_quality) == ((("EXTREME_BAR",), 0.5) if flag else ((), 1.0))


def test_zero_volume_candle_lowers_quality():
    rows = wave()
    rows[100] = rows[100].model_copy(update={"flags": frozenset({CandleFlag.ZERO_VOLUME})})
    assert (run(rows).quality_flags, run(rows).data_quality) == (("ZERO_VOLUME",), 0.5)


# --- khung lớn -----------------------------------------------------------------------------------

@pytest.mark.parametrize("h1,higher,want", [
    ("UP", ["UP", "UP"], "ALIGNED"), ("DOWN", ["DOWN", "DOWN"], "ALIGNED"),
    ("UP", ["UP", "FLAT"], "PARTIAL"), ("DOWN", ["FLAT", "FLAT"], "PARTIAL"),
    ("UP", ["UP", "DOWN"], "AGAINST"), ("DOWN", ["UP", "FLAT"], "AGAINST"),
    ("UP", [None, "DOWN"], "AGAINST"),  # đã biết một khung ngược thì khung kia không đổi được
    ("UP", ["UP", None], "UNKNOWN"), ("DOWN", [None, None], "UNKNOWN"),
    ("UP", ["FLAT", None], "UNKNOWN"), ("FLAT", ["UP", "UP"], "NO_TREND"),
    ("FLAT", [None, None], "NO_TREND")])
def test_alignment(h1, higher, want):
    assert alignment(h1, higher) == want


def test_higher_timeframes_use_the_same_trend_rule():
    down = UP | {Timeframe.D1: big(Timeframe.D1, -1, end=D1_END)}
    o = run(wave(slope=0.8), higher=down)
    h4, d1 = o.features["higher"]
    assert (h4["timeframe"], h4["trend"], h4["status"], h4["as_of"]) == (
        "4h", "UP", "HEALTHY", H4_END.isoformat())
    assert (d1["timeframe"], d1["trend"], d1["as_of"]) == ("1d", "DOWN", D1_END.isoformat())
    # Đi đều 1 mỗi nến: EMA chạy sau giá đúng (n − 1) / 2 nến.
    assert (h4["ema20"], h4["ema50"]) == (5499 - 9.5, 5499 - 24.5)
    assert o.features["alignment"] == "AGAINST" and "HIGHER_TF_AGAINST" in o.drivers
    assert run(wave(slope=0.8)).features["alignment"] == "ALIGNED"
    assert (o.quality_flags, o.data_quality) == ((), 1.0)
    assert o.input["higher"]["4h"]["last_open"] == (H4_END - 4 * H).isoformat()
    assert o.input["higher"]["1d"]["hash"] != run(wave(slope=0.8)).input["higher"]["1d"]["hash"]


def test_higher_candle_closing_after_as_of_is_not_used():
    # Lúc 12:00 nến H4 đã về nhưng nến H1 cùng giờ chưa: kết quả vẫn là của lúc 11:00.
    late = T + 2 * H
    rows = [c.model_copy(update={k: getattr(c, k) + 2 * H for k in (
        "open_time", "ingested_at", "available_at")}) for c in wave(slope=0.8)]
    more = UP | {Timeframe.H4: big(Timeframe.H4, 1, end=T + 3 * H, n=WINDOW + 1)}
    o = run(rows, late + H + 5 * SEC, more)
    h4 = o.features["higher"][0]
    assert (o.as_of, h4["as_of"], h4["status"]) == (late, H4_END.isoformat(), "HEALTHY")
    assert o.input["higher"]["4h"]["bars"] == WINDOW


@pytest.mark.parametrize("tf,h4,code,status", [
    ("4h", [], "NO_CANDLES", "MISSING"),
    # Nến H4 vừa đóng chưa về: không được dùng tạm nến trước đó, dù chỉ trong vài giây.
    ("4h", big(Timeframe.H4, 1, end=H4_END - 4 * H), "STALE_INPUT", "STALE"),
    ("4h", big(Timeframe.H4, 1, end=H4_END, n=WINDOW - 1), "INSUFFICIENT_HISTORY", "INVALID"),
    ("1d", big(Timeframe.D1, 1, end=D1_END - 24 * H), "STALE_INPUT", "STALE"),
    ("1d", big(Timeframe.D1, 1, end=D1_END, n=WINDOW + 1)[:200]
     + big(Timeframe.D1, 1, end=D1_END, n=WINDOW + 1)[201:], "MISSING_CANDLES", "INVALID")])
def test_unknown_higher_timeframe_is_never_called_aligned(tf, h4, code, status):
    o = run(wave(slope=0.8), higher=UP | {Timeframe(tf): h4})
    (x,) = [c for c in o.features["higher"] if c["timeframe"] == tf]
    assert (x["status"], x["reasons"], x["trend"], x["ema20"]) == (status, [code], None, None)
    assert o.features["alignment"] == "UNKNOWN" and o.features["trend"] == "UP"
    assert (o.quality_flags, o.data_quality) == (("HIGHER_TF_UNKNOWN",), 0.5)
    assert o.status is SourceStatus.HEALTHY  # phần H1 vẫn dùng được


def test_no_higher_candles_at_all():
    o = run(wave(slope=0.8), higher={})
    assert [c["as_of"] for c in o.features["higher"]] == [None, None]
    assert o.features["alignment"] == "UNKNOWN"


# --- đỉnh / đáy, vùng giá ------------------------------------------------------------------------

def test_swing_needs_three_closed_candles_on_the_right():
    prices = [10, 11, 12, 15, 12, 11, 10]
    rows = [candle(i, p, n=7) for i, p in enumerate(prices)]
    assert find_swings(rows) == [Swing("HIGH", rows[3].open_time, 16.0)]
    assert find_swings(rows[:-1]) == []  # mới có 2 nến bên phải: chưa biết
    rows[5] = candle(5, 15, n=7)  # bằng nhau thì không phải đỉnh
    assert find_swings(rows) == []
    rows = [candle(i, 30 - p, n=7) for i, p in enumerate(prices)]
    assert find_swings(rows) == [Swing("LOW", rows[3].open_time, 14.0)]
    rows[5] = candle(5, 15, n=7)
    assert find_swings(rows) == []


def test_levels_group_close_prices_and_never_chain():
    assert cluster_levels([100, 100.5, 105, 110, 110.4, 110.1], 0.5, 1) == [
        {"low": 100, "high": 100.5, "touches": 2}, {"low": 110, "high": 110.4, "touches": 3}]
    # Cách đều 0,5: không giới hạn độ rộng thì thành một vùng rộng 2,5.
    assert [(v["low"], v["high"]) for v in cluster_levels(
        [1, 1.5, 2, 2.5, 3, 3.5], 0.5, 1)] == [(1, 2), (2.5, 3.5)]


def test_support_below_resistance_above_with_distance():
    f = run(wave()).features
    sup, res = f["support"], f["resistance"]
    assert sup["high"] < f["close"] < res["low"] and min(sup["touches"], res["touches"]) >= 2
    assert sup["distance_atr"] == round((f["close"] - sup["high"]) / f["atr14"], 2)
    assert res["distance_atr"] == round((res["low"] - f["close"]) / f["atr14"], 2)


def test_level_around_the_price_is_neither_support_nor_resistance(monkeypatch):
    rows = wave()
    close = float(rows[-1].close)
    monkeypatch.setattr(technical, "cluster_levels", lambda *a: [
        {"low": close - 1, "high": close + 1, "touches": 2}])
    f = run(rows).features
    assert f["support"] is None and f["resistance"] is None


def test_no_level_is_none_not_a_guess():
    f = run([candle(i, 1000 + i) for i in range(WINDOW)]).features
    assert f["support"] is None and f["resistance"] is None and f["structure"] == "UNKNOWN"


def test_mixed_structure():
    s = [Swing("HIGH", T, 10), Swing("LOW", T, 5), Swing("HIGH", T, 11), Swing("LOW", T, 4)]
    assert structure(s) == "MIXED" and structure(s[:3]) == "UNKNOWN"


# --- dữ liệu hỏng: không có đặc trưng nào --------------------------------------------------------

def broken(name):
    rows = wave()
    if name == "gap":
        return [candle(0, 1000, n=WINDOW + 1), *rows[:200], *rows[201:]], NOW
    if name == "frozen":
        for i in range(100, 104):
            rows[i] = candle(i, 1000)
    return {"none": [], "short": rows[1:]}.get(name, rows), \
        T + H + timedelta(minutes=2) if name == "stale" else NOW


@pytest.mark.parametrize("name,code,status", [
    ("none", "NO_CANDLES", SourceStatus.MISSING), ("stale", "STALE_INPUT", SourceStatus.STALE),
    ("short", "INSUFFICIENT_HISTORY", SourceStatus.INVALID),
    ("gap", "MISSING_CANDLES", SourceStatus.INVALID),
    ("frozen", "FROZEN_PRICE", SourceStatus.INVALID)])
def test_bad_input_gives_no_features(name, code, status):
    rows, now = broken(name)
    o = run(rows, now)
    assert (o.drivers, o.status, o.features, o.data_quality) == ((code,), status, {}, 0)
    assert not o.usable_at(now)


def test_limits_just_inside():
    rows = wave()
    assert run(rows, T + H + timedelta(minutes=2) - SEC).status is SourceStatus.HEALTHY
    for i in range(100, 103):  # 3 nến giống hệt: chưa phải đứng giá
        rows[i] = candle(i, 1000)
    assert run(rows).status is SourceStatus.HEALTHY


def test_only_the_last_window_counts():
    rows = wave(WINDOW + 40)
    a, b = run(rows), run(rows[40:])
    assert a == b and a.input["bars"] == WINDOW


def test_input_hash_follows_prices_and_revisions():
    rows = wave()
    base = run(rows).input["hash"]
    rows[7] = rows[7].model_copy(update={"revision": 1, "flags": frozenset({CandleFlag.REVISED})})
    o = run(rows)
    assert o.input["hash"] != base and o.input["revised"] == 1


# --- contract ------------------------------------------------------------------------------------

@pytest.mark.parametrize("over", [
    {"as_of": NOW + SEC}, {"expires_at": T}, {"data_quality": 1.1}, {"features": {}},
    {"status": SourceStatus.STALE}, {"data_quality": 0}, {"features": {"x": float("nan")}},
    {"input": {"x": [float("inf")]}},
    {"status": SourceStatus.STALE, "data_quality": 0}])
def test_contract_rejects(over):
    o = run(wave())
    with pytest.raises(ValidationError):
        o.model_copy(update=over)


def test_usable_only_between_computed_and_expiry():
    o = run(wave())
    assert o.usable_at(NOW) and o.usable_at(o.expires_at - SEC)
    assert not o.usable_at(o.expires_at) and not o.usable_at(NOW - SEC)


# --- chạy qua bộ điều phối, kho thật -------------------------------------------------------------

@pytest.fixture
def world(pg_repo):
    """Lịch sử nạp lần đầu, rồi một nến mới nhận trực tiếp."""
    store = CandleStore(pg_repo)

    def rows(lo, hi):
        return [row(T - k * H, close=f"{100.2 + (k % 7) / 10:.1f}") for k in range(hi, lo - 1, -1)]
    store.ingest(S, rows(2, WINDOW + 5), server_time=T - H, ingested_at=T - H + 30 * SEC,
                 backfill=True)
    for tf, end in ((Timeframe.H4, H4_END), (Timeframe.D1, D1_END)):
        store.ingest(replace(S, timeframe=tf), [
            row(end - k * DELTAS[tf], close=f"{100.2 + (k % 7) / 10:.1f}", tf=tf)
            for k in range(WINDOW + 3, 0, -1)], server_time=T - H, ingested_at=T - H + 30 * SEC,
            backfill=True)
    store.ingest(S, rows(1, 1), server_time=T, ingested_at=T + 20 * SEC, backfill=False)
    return pg_repo, store


def only_technical(repo):
    return (technical_handler(CandleStore(repo)),)


def tick(repo, now):
    events, jobs = EventLogStore(repo), JobLogStore(repo)
    runner = JobRunner(jobs, events, only_technical(repo), clock=lambda: now)
    EventScanner(events, runner, clock=lambda: now).run_once()
    runner.run_once()
    return [r for r in jobs.latest([e.event_id for e in events.read(
        as_of=now, since=now - timedelta(days=2))]).values()]


def test_new_h1_candle_runs_once_and_replays_identically(world):
    repo, _ = world
    (r,) = tick(repo, NOW)
    assert (r.job_type, r.version, r.state) == ("TECHNICAL", VERSION, JobState.SUCCEEDED)
    o = AnalystOutput.model_validate(r.result)
    assert (o.symbol, o.timeframe, o.as_of, o.computed_at) == ("BTCUSDT", Timeframe.H1, T, NOW)
    assert [c["status"] for c in o.features["higher"]] == ["HEALTHY"] * 2
    assert o.usable_at(NOW) and o.input["last_open"] == (T - H).isoformat()
    assert tick(repo, NOW + timedelta(minutes=1)) == [r]
    rep = replay(repo, only_technical(repo), now=NOW + H)
    assert (rep.jobs, rep.problems) == (1, [])


def test_later_data_never_changes_a_past_result(world):
    repo, store = world
    before = tick(repo, NOW)[0].result
    # Sàn sửa nến cũ và có nến mới: kết quả tính lại tại giờ cũ không đổi.
    store.ingest(S, [row(T - 2 * H, close="100.9"), row(T)], server_time=T + H,
                 ingested_at=T + H + 20 * SEC, backfill=False)
    (h,) = only_technical(repo)
    events = EventLogStore(repo).read(as_of=NOW, since=NOW - H)
    assert h.run(events[0], NOW).items() == before.items()
    later = h.run(events[0], T + H + 30 * SEC)
    assert later["input"]["revised"] == 1 and later["input"]["hash"] != before["input"]["hash"]


@pytest.mark.parametrize("subject", ["MAINNET:BTCUSDT:5m", "TESTNET:BTCUSDT:1h", "MAINNET:X:1h"])
def test_other_candles_are_ignored(world, subject):
    repo, store = world
    h = technical_handler(store)
    tick(repo, NOW)
    (e,) = EventLogStore(repo).read(as_of=NOW, since=NOW - H)
    assert h.wants(e) and not h.wants(replace(e, subject=subject))
    assert not h.wants(replace(e, event_type=EventType.METRIC_UPDATED))


def test_late_h4_candle_triggers_another_run_with_the_full_picture(world):
    repo, store = world
    tick(repo, NOW)
    noon = T + 3 * H
    store.ingest(S, [row(T), row(T + H), row(T + 2 * H)], server_time=noon,
                 ingested_at=noon + 20 * SEC, backfill=False)
    jobs = JobLogStore(repo)
    tick(repo, noon + 21 * SEC)
    first = jobs.last_result("TECHNICAL", VERSION, "BTCUSDT")["features"]["higher"]
    assert [c["status"] for c in first] == ["STALE", "HEALTHY"]
    store.ingest(replace(S, timeframe=Timeframe.H4), [row(noon - 4 * H, tf=Timeframe.H4)],
                 server_time=noon, ingested_at=noon + 25 * SEC, backfill=False)
    tick(repo, noon + 31 * SEC)
    last = jobs.last_result("TECHNICAL", VERSION, "BTCUSDT")
    assert [c["status"] for c in last["features"]["higher"]] == ["HEALTHY"] * 2
    assert last["quality_flags"] == [] and last["as_of"] == "2026-12-22T12:00:00Z"
    rep = replay(repo, only_technical(repo), now=noon + H)
    assert (rep.jobs, rep.problems) == (3, [])


def test_h4_candle_arriving_before_the_h1_one_does_not_cost_history(world):
    repo, store = world
    tick(repo, NOW)
    noon = T + 3 * H
    store.ingest(S, [row(T), row(T + H)], server_time=noon - H, ingested_at=noon - H + 20 * SEC,
                 backfill=False)
    store.ingest(replace(S, timeframe=Timeframe.H4), [row(noon - 4 * H, tf=Timeframe.H4)],
                 server_time=noon, ingested_at=noon + 20 * SEC, backfill=False)
    tick(repo, noon + 21 * SEC)
    r = JobLogStore(repo).last_result("TECHNICAL", VERSION, "BTCUSDT")
    assert r["as_of"] == "2026-12-22T11:00:00Z"
    h4 = r["features"]["higher"][0]
    assert (h4["status"], h4["as_of"]) == ("HEALTHY", H4_END.isoformat())


def test_catching_up_after_downtime_runs_only_once(world):
    repo, store = world
    store.ingest(S, [row(T), row(T + H)], server_time=T + 2 * H, ingested_at=T + 2 * H + 20 * SEC,
                 backfill=False)
    (r,) = tick(repo, T + 2 * H + 30 * SEC)
    assert r.result["as_of"] == (T + 2 * H).isoformat().replace("+00:00", "Z")
