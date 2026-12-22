"""GĐ3 — POS-01 (case 3-C24..C28): vị thế đang khác thường ngày ra sao, bản luật."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from crypto_trading.analysts import positioning as pa
from crypto_trading.analysts.positioning import (
    ANALYST,
    MIN_HOURS,
    USED,
    VERSION,
    WINDOW,
    analyze,
    level,
    positioning_handler,
    rank,
)
from crypto_trading.common.enums import BinanceEnv, Metric, SourceStatus
from crypto_trading.contracts.analyst import AnalystOutput
from crypto_trading.ingestion.positioning import GRACE
from crypto_trading.orchestrator.events import EventType
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import JobRunner, JobState
from crypto_trading.orchestrator.replay import replay
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.metrics import MetricStore, Point
from tests.test_candles import H, T

MAIN, BTC, ETH, M = BinanceEnv.MAINNET, "BTCUSDT", "ETHUSDT", Metric
SEC, MIN, DAY = timedelta(seconds=1), timedelta(minutes=1), timedelta(days=1)
OK, STALE, MISSING, INVALID = (SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING,
                               SourceStatus.INVALID)
NOW = T + 66 * SEC  # lúc số của giờ T về tới bot (đo thật)
#: Kỳ funding gần nhất: một giờ trước ``T``.
F_AT = T - H


def z(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def points(values: dict[datetime, object]) -> list[Point]:
    return [Point(t, Decimal(str(v)), t, 0, ()) for t, v in sorted(values.items())]


def world(*, oi=(100, 100), price=(50_000, 50_000), glob=0.6, top=0.6, rate="0.00005", step=8,
          hours=WINDOW):
    """Số của ``hours`` giờ cuối. ``oi``, ``price``: (24 giờ trước, bây giờ). Long/short: cao thấp
    đều quanh 0,6; giờ cuối là ``glob`` / ``top``."""
    ts = [T - k * H for k in range(hours - 1, -1, -1)]
    ois = {t: oi[0] for t in ts} | {T: oi[1]}
    values = {t: oi[0] * price[0] for t in ts} | {T: oi[1] * price[1]}
    wave = {t: Decimal("0.5") + Decimal(i % 200) / 1000 for i, t in enumerate(ts)}
    return {M.OPEN_INTEREST: points(ois), M.OPEN_INTEREST_VALUE: points(values),
            M.GLOBAL_LONG_ACCOUNT: points(wave | {T: glob}),
            M.TOP_LONG_POSITION: points(wave | {T: top}),
            M.FUNDING_RATE: points({F_AT - step * H: "0.0001", F_AT: rate})}


def run(data=None, now=NOW) -> AnalystOutput:
    return analyze(world() if data is None else data, symbol=BTC, now=now)


def without(data, metric, *times):
    return data | {metric: [p for p in data[metric] if p.at not in times]}


# --- tính tay ------------------------------------------------------------------------------------

def test_hand_checked_day():
    # OI 100 → 104 (+4 %); giá 50 000 → 49 000 (−2 %); funding 0,005 % mỗi 8 giờ.
    o = run(world(oi=(100, 104), price=(50_000, 49_000), glob=0.75, top=0.45))
    assert (o.status, o.symbol, o.timeframe, o.as_of, o.computed_at) == (OK, BTC, None, T, NOW)
    assert (o.data_quality, o.quality_flags) == (1, ())
    assert o.features == {
        "price": 49_000, "price_change_24h": -2, "price_move": "DOWN", "open_interest": 104,
        "oi_change_24h": 4, "oi_move": "UP", "global_long": 0.75, "global_long_rank": 1,
        "global_long_level": "HIGH", "top_long": 0.45, "top_long_rank": 0, "top_long_level": "LOW",
        "funding_rate": 0.00005, "funding_at": F_AT.isoformat(), "funding_interval_hours": 8,
        "funding_8h": 0.00005, "funding_level": "NORMAL"}
    assert o.drivers == ("OI_UP", "PRICE_DOWN", "FUNDING_NORMAL", "GLOBAL_LONG_HIGH",
                         "TOP_LONG_LOW")
    assert o.risk_flags == ("OI_UP_PRICE_DOWN",)
    assert (o.input["hours"], o.input["revised"], len(o.input["hash"])) == (WINDOW, 0, 16)


@pytest.mark.parametrize("values,want", [
    ([1, 2, 3, 4], 1), ([4, 3, 2, 1], 0), ([1, 3, 9, 9, 2], 0.25), ([5, 5, 5], 0.5),
    ([1, 5, 5], 0.75)])
def test_rank_by_hand(values, want):
    assert rank([Decimal(v) for v in values]) == want


@pytest.mark.parametrize("r,want", [(0, "LOW"), (0.1, "LOW"), (0.1001, "NORMAL"),
                                    (0.8999, "NORMAL"), (0.9, "HIGH"), (1, "HIGH")])
def test_level_edges(r, want):
    assert level(r) == want


@pytest.mark.parametrize("oi,price,moves,risk", [
    (103, 49_250, ("UP", "DOWN"), True), (102.99, 49_250, ("FLAT", "DOWN"), False),
    (103, 49_251, ("UP", "FLAT"), False), (103, 50_750, ("UP", "UP"), False),
    (97, 50_750, ("DOWN", "UP"), False), (97, 49_250, ("DOWN", "DOWN"), False),
    (97.01, 50_749, ("FLAT", "FLAT"), False)])
def test_moves_at_the_thresholds(oi, price, moves, risk):
    o = run(world(oi=(100, oi), price=(50_000, price)))
    assert (o.features["oi_move"], o.features["price_move"]) == moves
    assert o.risk_flags == (("OI_UP_PRICE_DOWN",) if risk else ())


@pytest.mark.parametrize("rate,step,per_8h,want", [
    ("-0.00000001", 8, -1e-8, "NEGATIVE"), ("0", 8, 0, "NORMAL"), ("0.0001", 8, 1e-4, "NORMAL"),
    ("0.00010001", 8, 1.0001e-4, "HIGH"),
    # Chu kỳ 4 giờ: mức gốc là 0,005 % mỗi kỳ.
    ("0.00005", 4, 1e-4, "NORMAL"), ("0.00006", 4, 1.2e-4, "HIGH"), ("0.00002", 1, 1.6e-4, "HIGH")])
def test_funding_is_compared_per_8_hours(rate, step, per_8h, want):
    d = world(rate=rate, step=step)
    f = run(d | {M.FUNDING_RATE: points({T - step * H: "0.0001", T: rate})}).features
    assert (f["funding_8h"], f["funding_level"], f["funding_interval_hours"]) == (
        per_8h, want, step)


def test_most_accounts_long_is_normal_when_it_always_is():
    # Phía mua chiếm 90 % suốt 28 ngày: không gọi là "đông khác thường".
    d = world()
    flat = [replace(p, value=Decimal("0.9")) for p in d[M.GLOBAL_LONG_ACCOUNT]]
    f = run(d | {M.GLOBAL_LONG_ACCOUNT: flat}).features
    assert (f["global_long"], f["global_long_rank"], f["global_long_level"]) == (0.9, 0.5, "NORMAL")


def test_compared_with_exactly_the_last_28_days():
    d = world(glob=0.699, hours=WINDOW + 24)
    old = d[M.GLOBAL_LONG_ACCOUNT]
    changed = [replace(p, value=Decimal("0.99")) if p.at <= T - WINDOW * H else p for p in old]
    assert run(d | {M.GLOBAL_LONG_ACCOUNT: changed}).features == run(d).features
    inside = [replace(p, value=Decimal("0.99")) if p.at == T - (WINDOW - 1) * H else p for p in old]
    assert run(d | {M.GLOBAL_LONG_ACCOUNT: inside}).features != run(d).features


def test_window_is_28_days_and_needs_95_percent():
    # Ghi số cụ thể: đổi hằng số là đổi kết quả, phải tăng ``VERSION``.
    assert (WINDOW, MIN_HOURS, VERSION) == (672, 638, "positioning-1")
    assert run(world(hours=638)).status is OK and run(world(hours=637)).status is INVALID


def test_input_hash_covers_exactly_the_numbers_used():
    d = world()

    def digest(metric=None, t=None, **change):
        rows = d if metric is None else d | {
            metric: [replace(p, **change) if p.at == t else p for p in d[metric]]}
        return run(rows).input["hash"]
    used = [(M.OPEN_INTEREST, T), (M.OPEN_INTEREST, T - DAY), (M.OPEN_INTEREST_VALUE, T - DAY),
            (M.GLOBAL_LONG_ACCOUNT, T - 300 * H), (M.TOP_LONG_POSITION, T), (M.FUNDING_RATE, F_AT)]
    hashes = {digest(m, t, value=Decimal("0.123")) for m, t in used}
    assert len(hashes | {digest(M.OPEN_INTEREST, T, revision=1), digest()}) == len(used) + 2
    assert digest(M.OPEN_INTEREST, T - 5 * H, value=Decimal(9), revision=1) == digest()


# --- các nhóm về lệch nhau -----------------------------------------------------------------------

@pytest.mark.parametrize("late", pa.HOURLY)
def test_newest_hour_that_every_group_has(late):
    # Đo thật 07:00 UTC 22/12/2026: long/short về sau 3 giây, open interest sau 64 giây.
    d = world(oi=(100, 110), glob=0.75, top=0.75, hours=WINDOW + 1)
    o = run(without(d, late, T))
    assert (o.status, o.as_of) == (OK, T - H)
    assert o.features["oi_change_24h"] == 0 and o.features["global_long_rank"] < 1
    assert o.expires_at == T + GRACE  # vẫn hết hạn theo giờ của số liệu, không theo lúc chạy


# --- hạn dùng ------------------------------------------------------------------------------------

def test_result_expires_when_the_next_hour_is_really_late():
    o = run()
    assert o.expires_at == T + H + GRACE
    assert run(now=o.expires_at - SEC).status is OK
    late = run(now=o.expires_at)
    assert (late.status, late.drivers, late.features) == (STALE, ("METRICS_STALE",), {})


def test_result_expires_when_the_next_funding_is_really_late():
    d = world() | {M.FUNDING_RATE: points({T - 16 * H: 0, T - 8 * H: 0})}
    o = run(d, T + GRACE - SEC)  # funding của giờ T chưa về
    assert (o.status, o.expires_at) == (OK, T + GRACE)
    late = run(d, T + GRACE)
    assert (late.status, late.drivers) == (STALE, ("FUNDING_STALE",))


# --- dữ liệu xấu: không có số nào ----------------------------------------------------------------

def bad(name):
    d = world()
    if name == "chưa có gì":
        return {m: [] for m in USED}
    if name == "chưa có funding":
        return d | {M.FUNDING_RATE: []}
    if name == "thiếu một nhóm":
        return d | {M.TOP_LONG_POSITION: []}
    if name == "không giờ nào chung":
        return d | {M.OPEN_INTEREST: points({T + H: 1})}
    if name == "thiếu OI 24 giờ trước":
        return without(d, M.OPEN_INTEREST, T - DAY)
    if name == "thiếu giá 24 giờ trước":
        return without(d, M.OPEN_INTEREST_VALUE, T - DAY)
    if name == "lịch sử ngắn":
        return world(hours=MIN_HOURS - 1)
    if name == "một kỳ funding":
        return d | {M.FUNDING_RATE: points({F_AT: 0})}
    if name == "sót kỳ funding":
        return d | {M.FUNDING_RATE: points({F_AT - 16 * H: 0, F_AT: 0})}
    if name == "chu kỳ funding lạ":
        return d | {M.FUNDING_RATE: points({F_AT - 3 * H: 0, F_AT: 0})}
    raise AssertionError(name)


@pytest.mark.parametrize("name,codes,status", [
    ("chưa có gì", ("NO_METRICS",), MISSING), ("chưa có funding", ("NO_METRICS",), MISSING),
    ("thiếu một nhóm", ("NO_METRICS",), MISSING), ("không giờ nào chung", ("NO_METRICS",), MISSING),
    ("thiếu OI 24 giờ trước", ("DAY_AGO_MISSING",), INVALID),
    ("thiếu giá 24 giờ trước", ("DAY_AGO_MISSING",), INVALID),
    ("lịch sử ngắn", ("METRICS_HISTORY_SHORT",), INVALID),
    ("một kỳ funding", ("FUNDING_GAP",), INVALID), ("sót kỳ funding", ("FUNDING_GAP",), INVALID),
    ("chu kỳ funding lạ", ("FUNDING_GAP",), INVALID)])
def test_bad_input_gives_no_features(name, codes, status):
    o = run(bad(name))
    assert (o.drivers, o.status, o.features, o.data_quality, o.risk_flags) == (
        codes, status, {}, 0, ())
    assert not o.usable_at(NOW) and o.expires_at == o.as_of + H + GRACE


def test_missing_hours_lower_quality_until_too_many():
    d = world()
    for m in (M.GLOBAL_LONG_ACCOUNT, M.TOP_LONG_POSITION):
        o = run(without(d, m, T - 100 * H))
        assert (o.status, o.quality_flags, o.data_quality, o.input["hours"]) == (
            OK, ("HOURS_MISSING",), 0.5, WINDOW - 1)
    gone = [T - k * H for k in range(30, 30 + WINDOW - MIN_HOURS)]
    assert run(without(d, M.GLOBAL_LONG_ACCOUNT, *gone)).status is OK
    o = run(without(d, M.GLOBAL_LONG_ACCOUNT, *gone, T - 5 * H))
    assert (o.status, o.drivers) == (INVALID, ("METRICS_HISTORY_SHORT",))


# --- chạy qua bộ điều phối, kho thật -------------------------------------------------------------

GROUPS = {"oi": (M.OPEN_INTEREST, M.OPEN_INTEREST_VALUE), "glob": (M.GLOBAL_LONG_ACCOUNT,),
          "top": (M.TOP_LONG_POSITION,), "fund": (M.FUNDING_RATE,)}


def hour(i, metric):
    v = {M.OPEN_INTEREST: 100 + i % 5, M.OPEN_INTEREST_VALUE: (100 + i % 5) * 50_000,
         M.FUNDING_RATE: "0.00005"}
    return Decimal(str(v.get(metric, Decimal("0.6") + Decimal(i % 50) / 1000)))


def write(store, symbol, group, times, seen, *, bump=0, lag=None):
    rows = [(t, {m: hour((t - T) // H, m) + bump for m in GROUPS[group]}) for t in times]
    return store.write(MAIN, symbol, rows, ingested_at=seen, backfill_lag=lag)


@pytest.fixture
def rig(pg_repo):
    store = MetricStore(pg_repo)
    past = [T - k * H for k in range(WINDOW + 5, 0, -1)]
    for s in (BTC, ETH):
        for g in ("oi", "glob", "top"):
            write(store, s, g, past, T - 30 * MIN, lag=H)
        write(store, s, "fund", [T - 9 * H, F_AT], T - 30 * MIN, lag=MIN)
    return pg_repo, store


def arrive(store, *groups, at=T, seen=NOW, symbol=BTC, **kw):
    for k, g in enumerate(groups):
        write(store, symbol, g, [at], seen + k * timedelta(milliseconds=150), **kw)


def tick(repo, now):
    events, jobs = EventLogStore(repo), JobLogStore(repo)
    runner = JobRunner(jobs, events, build_handlers(repo), clock=lambda: now)
    EventScanner(events, runner, clock=lambda: now).run_once()
    runner.run_once()
    rows = jobs.latest([e.event_id for e in events.read(as_of=now, since=now - 2 * DAY)])
    return sorted((r for r in rows.values() if r.job_type == ANALYST), key=lambda r: r.at)


def test_one_run_per_pair_and_hour_and_replays_identically(rig):
    repo, store = rig
    assert tick(repo, T) == []  # nạp lịch sử lần đầu không phải việc vừa xảy ra
    arrive(store, "oi", "glob", "top")
    arrive(store, "oi", "glob", "top", symbol=ETH, seen=NOW + SEC)
    rows = tick(repo, NOW + 5 * SEC)
    assert [(r.version, r.state) for r in rows] == [(VERSION, JobState.SUCCEEDED)] * 2
    outs = [AnalystOutput.model_validate(r.result) for r in rows]
    assert {o.symbol for o in outs} == {BTC, ETH}
    assert all((o.status, o.as_of, o.input["hours"]) == (OK, T, WINDOW) for o in outs)
    assert tick(repo, NOW + MIN) == rows
    rep = replay(repo, build_handlers(repo), now=NOW + H)
    assert (rep.jobs, rep.problems) == (2, [])


def test_group_that_arrives_late_makes_it_run_again(rig):
    repo, store = rig
    arrive(store, "glob", "top", seen=T + 3 * SEC)
    (first,) = tick(repo, T + 10 * SEC)
    assert first.result["as_of"] == z(T - H)
    arrive(store, "oi", seen=T + 64 * SEC)
    rows = tick(repo, T + 70 * SEC)
    assert [r.result["as_of"] for r in rows] == [z(T - H), z(T)]
    assert JobLogStore(repo).last_result(ANALYST, VERSION, BTC) == rows[1].result
    assert replay(repo, build_handlers(repo), now=NOW + H).problems == []


def test_row_still_being_written_does_not_change_the_replay(rig):
    # Job chạy lúc số của nhóm sau đã lấy giờ nhưng chưa ghi xong: kết quả chỉ dựa vào những gì có
    # trước sự kiện, nên tính lại vẫn ra y hệt.
    repo, store = rig
    arrive(store, "oi", "glob", seen=NOW)
    (r,) = tick(repo, NOW + 2 * SEC)
    arrive(store, "top", seen=NOW + SEC)  # giờ nhận trước lúc job chạy, ghi xong sau đó
    assert positioning_handler(store).run(
        next(e for e in EventLogStore(repo).read(as_of=NOW + 2 * SEC)
             if e.event_id == r.event_id), NOW + 2 * SEC) == r.result


def test_later_data_and_revisions_never_change_a_past_result(rig):
    repo, store = rig
    arrive(store, "oi", "glob", "top")
    (r,) = tick(repo, NOW + 5 * SEC)
    arrive(store, "oi", "glob", "top", at=T + H, seen=NOW + H)
    write(store, BTC, "oi", [T - DAY], NOW + H, bump=7)
    rows = tick(repo, NOW + H + 5 * SEC)
    assert rows[0] == r and rows[1].result["input"]["revised"] == 0  # giờ T − 24 đã ra ngoài
    write(store, BTC, "oi", [T + H], NOW + H + MIN, bump=7)  # sàn sửa số → chạy lại
    again = tick(repo, NOW + H + 2 * MIN)[-1].result
    assert again["input"]["revised"] == 2  # số coin và giá trị USDT
    assert again["input"]["hash"] != rows[1].result["input"]["hash"]
    assert replay(repo, build_handlers(repo), now=NOW + 2 * H).problems == []


def test_catching_up_after_downtime_runs_once_with_the_last_hour(rig):
    repo, store = rig
    seen = T + 3 * H + 5 * MIN
    for g in ("oi", "glob", "top"):
        write(store, BTC, g, [T + k * H for k in range(4)], seen)
    (r,) = tick(repo, seen + 5 * SEC)
    assert r.result["as_of"] == z(T + 3 * H) and r.result["status"] == "HEALTHY"


def test_wants_only_the_numbers_it_uses(rig):
    repo, store = rig
    h = positioning_handler(store)
    arrive(store, "oi")
    tick(repo, NOW)
    e = EventLogStore(repo).read(as_of=NOW)[0]
    subject = "MAINNET:{}:{}".format
    assert all(h.wants(replace(e, subject=subject(s, m))) for s in (BTC, ETH) for m in USED)
    assert len({h.group(replace(e, subject=subject(BTC, m))) for m in USED}) == 1
    assert h.group(replace(e, subject=subject(ETH, M.OPEN_INTEREST))) != h.group(e)
    for other in (subject(BTC, M.TOP_LONG_ACCOUNT), subject("DOGEUSDT", M.OPEN_INTEREST),
                  "TESTNET:BTCUSDT:OPEN_INTEREST"):
        assert not h.wants(replace(e, subject=other))
    assert not h.wants(replace(e, event_type=EventType.CANDLE_CLOSED))
