"""ING-08/09 (case 1-C16): funding, open interest, long/short."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, Metric, SourceStatus
from crypto_trading.common.time import from_epoch_ms, to_epoch_ms
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion import positioning as po
from crypto_trading.ingestion.positioning import Group, PositioningFeed, parse_row, parse_rows
from crypto_trading.storage.metrics import MetricStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_candles import H, T

MAIN, BTC = BinanceEnv.MAINNET, "BTCUSDT"
M = Metric
OK, STALE, MISSING, INVALID = (SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING,
                               SourceStatus.INVALID)
SEC, MIN = timedelta(seconds=1), timedelta(minutes=1)
# Dòng thật từ fapi.binance.com, lấy 2026-12-22.
FUND = {"symbol": BTC, "fundingTime": 1797897600001, "fundingRate": "-0.00000905",
        "markPrice": "45020.20000000", "rateType": "Regular"}
OI = {"symbol": BTC, "sumOpenInterest": "116093.12500000",
      "sumOpenInterestValue": "5319712048.25000000", "CMCCirculatingSupply": "20119925.00000000",
      "timestamp": 1797912000000}
LS = {"symbol": BTC, "longAccount": "0.7455", "longShortRatio": "2.9293", "shortAccount": "0.2545",
      "timestamp": 1797912000000}


def test_real_rows_hand_checked():
    at, v = parse_row(Group.FUNDING, BTC, FUND)
    assert at.isoformat() == "2026-12-22T00:00:00+00:00"  # lệch 1 ms → về giờ tròn
    assert v == {M.FUNDING_RATE: Decimal("-0.00000905"), M.FUNDING_MARK_PRICE: Decimal("45020.2")}
    at, v = parse_row(Group.OPEN_INTEREST, BTC, OI)
    assert at.isoformat() == "2026-12-22T04:00:00+00:00"
    assert v[M.OPEN_INTEREST] == Decimal("116093.125")
    assert parse_row(Group.GLOBAL_ACCOUNT, BTC, LS)[1] == {M.GLOBAL_LONG_ACCOUNT: Decimal("0.7455")}


@pytest.mark.parametrize("group,row,code", [
    (Group.FUNDING, FUND | {"symbol": "ETHUSDT"}, "BAD_SHAPE"), (Group.FUNDING, [], "BAD_SHAPE"),
    (Group.FUNDING, FUND | {"fundingTime": 1797897600000 + 61_000}, "BAD_TIME"),
    (Group.FUNDING, FUND | {"fundingTime": "x"}, "BAD_TIME"),
    (Group.FUNDING, FUND | {"rateType": "Special"}, "SPECIAL_RATE"),
    (Group.FUNDING, FUND | {"fundingRate": "NaN"}, "BAD_NUMBER"),
    (Group.FUNDING, FUND | {"fundingRate": 0.1}, "BAD_NUMBER"),
    (Group.FUNDING, FUND | {"markPrice": ""}, "BAD_NUMBER"),
    (Group.OPEN_INTEREST, OI | {"timestamp": 1797912000001}, "BAD_TIME"),
    (Group.OPEN_INTEREST, OI | {"sumOpenInterest": "0"}, "BAD_NUMBER"),
    (Group.OPEN_INTEREST, {k: v for k, v in OI.items() if k != "sumOpenInterest"}, "BAD_SHAPE"),
    # Tài liệu sàn mô tả lẫn long / short → đảo hai trường phải bị phát hiện.
    (Group.TOP_POSITION, LS | {"longAccount": "0.2545", "shortAccount": "0.7455"},
     "RATIO_MISMATCH"),
    (Group.TOP_POSITION, LS | {"shortAccount": "0.3545"}, "RATIO_MISMATCH"),
    # Ba số khớp nhau nhưng tổng ≠ 1.
    (Group.TOP_POSITION, LS | {"longAccount": "0.8", "shortAccount": "0.4", "longShortRatio": "2"},
     "RATIO_MISMATCH")])
def test_bad_rows(group, row, code):
    with pytest.raises(ValueError, match=f"^{code}$"):
        parse_row(group, BTC, row)


def test_conflicts_future_and_duplicates():
    now = from_epoch_ms(1797912000000)
    other = OI | {"sumOpenInterest": "1"}
    later = OI | {"timestamp": 1797912000000 + 3_600_000}
    earlier = OI | {"timestamp": 1797912000000 - 3_600_000}
    rows, bad = parse_rows(Group.OPEN_INTEREST, BTC, [OI, other, later, earlier, earlier], now)
    assert [t for t, _ in rows] == [now - H]
    assert bad == {"IN_FUTURE": 1, "CONFLICTING_DUPLICATE": 1}


# --- kho -----------------------------------------------------------------------------------------


@pytest.fixture
def store(pg_repo):
    return MetricStore(pg_repo)


def put(store, at, value, *, seen, lag=None, metric=M.OPEN_INTEREST, env=MAIN):
    return store.write(env, BTC, [(at, {metric: Decimal(value)})], ingested_at=seen,
                       backfill_lag=lag)


def known(store, as_of, **kw):
    return [str(p.value) for p in store.read(MAIN, BTC, M.OPEN_INTEREST, as_of=as_of, **kw)]


def test_store_point_in_time_and_revision(store):
    assert put(store, T, "10", seen=T + 5 * MIN).accepted == 1
    assert put(store, T, "10.0", seen=T + 9 * MIN).duplicates == 1
    assert put(store, T, "11", seen=T + H).revised == 1
    assert known(store, T + 5 * MIN - SEC) == [] and known(store, T + 5 * MIN) == ["10"]
    assert known(store, T + H - SEC) == ["10"] and known(store, T + H) == ["11"]
    put(store, T, "99", seen=T, env=BinanceEnv.TESTNET)
    assert known(store, T + 9 * H) == ["11"] and store.times(MAIN, BTC, M.OPEN_INTEREST) == [T]


def test_backfill_lag_never_claims_early_and_revision_not_backdated(store):
    put(store, T, "10", seen=T + 50 * H, lag=H)
    assert known(store, T + H - SEC) == [] and known(store, T + H) == ["10"]
    put(store, T, "12", seen=T + 60 * H, lag=H)  # sửa số khi nạp lịch sử: vẫn chỉ biết từ lúc nhận
    assert known(store, T + 59 * H) == ["10"] and known(store, T + 60 * H) == ["12"]


def test_db_refuses_lookahead(store, pg_repo):
    put(store, T, "10", seen=T)
    with pytest.raises(Exception, match="ck_metrics"), pg_repo.engine.begin() as c:
        c.execute(text("INSERT INTO market_metrics SELECT env,symbol,metric,at,9,value,ingested_at,"
                       "at - interval '1 second',flags FROM market_metrics"))


# --- sàn giả + vòng nạp --------------------------------------------------------------------------


class Fake:
    """Sàn giả: ``/futures/data`` từ chối > 30 ngày; ``publish`` = trễ công bố; funding lệch ms."""

    def __init__(self, now=T + 30 * MIN):
        self.now, self.hours, self.publish = now, 8, timedelta(0)
        self.absent, self.override = set(), {}
        self.calls, self.error, self.clock = [], None, None

    def sync_time(self):
        return to_epoch_ms(self.now)

    def funding_info(self):
        self.calls.append("info")
        if self.error:
            raise self.error
        return [{"symbol": "GTCUSDT", "fundingIntervalHours": 4},
                {"symbol": BTC, "fundingIntervalHours": self.hours}]

    def _times(self, start_ms, end_ms, step):
        t = datetime.fromtimestamp(0, T.tzinfo)
        lo, hi = from_epoch_ms(start_ms), from_epoch_ms(end_ms)
        t += -(-(lo - t) // step) * step
        while t <= min(hi, self.now - self.publish):
            if t not in self.absent:
                yield t
            t += step

    def funding_rates(self, symbol, *, start_ms, end_ms, limit):
        self.calls.append("FUNDING")
        return [FUND | {"fundingTime": to_epoch_ms(t) + 3} for t in
                self._times(start_ms - 3, end_ms - 3, self.hours * H)][:limit]

    def futures_stats(self, kind, symbol, *, start_ms, end_ms, limit):
        assert self.now - from_epoch_ms(start_ms) <= timedelta(days=30), "sàn từ chối -1130"
        self.calls.append(kind)
        base = OI if kind == "OPEN_INTEREST" else LS
        return [base | {"timestamp": to_epoch_ms(t)} | self.override.get((kind, t), {})
                for t in self._times(start_ms, end_ms, H)][:limit]


@pytest.fixture
def world(store):
    src = Fake()
    return src, store, PositioningFeed(src, store, MAIN, (BTC,), clock=lambda: src.now)


def view(feed, g=Group.OPEN_INTEREST):
    return next(v for v in feed.views(BTC) if v.group is g)


def test_first_load_full_history_then_quiet(world):
    src, store, feed = world
    assert {v.status for v in feed.views(BTC)} == {MISSING}
    assert feed.run_due() == 5 and {v.status for v in feed.views(BTC)} == {OK}
    oi = store.times(MAIN, BTC, M.OPEN_INTEREST)
    assert (oi[0], oi[-1], len(oi)) == (T - timedelta(days=29, hours=11), T, 708)
    f = store.times(MAIN, BTC, M.FUNDING_RATE)
    assert f[-1] == T.replace(hour=0) and len(f) == 2190  # 730 ngày × 3, qua 3 trang
    a, b = store.read(MAIN, BTC, M.OPEN_INTEREST, as_of=src.now, limit=2)
    assert (a.at, a.available_at) == (T - H, T) and a.flags == b.flags == ("BACKFILL",)
    assert (b.at, b.available_at) == (T, src.now)  # vừa nhận thật → không cần đợi đủ 1 giờ
    n = len(src.calls)
    src.now += 20 * MIN
    assert feed.run_due() == 0 and len(src.calls) == n


def test_new_hour_polls_until_published_not_backdated(world):
    src, store, feed = world
    feed.run_due()
    src.publish = 7 * MIN
    src.now = T + H + po.SETTLE
    assert feed.run_due() == 4 and view(feed).last_at == T  # sàn chưa công bố
    src.now += 30 * SEC
    assert feed.run_due() == 0  # hỏi mỗi phút, không dồn dập
    src.now = T + H + 7 * MIN
    assert feed.run_due() == 4 and view(feed).last_at == T + H
    p = store.read(MAIN, BTC, M.TOP_LONG_ACCOUNT, as_of=src.now)[0]
    assert p.available_at == src.now and p.flags == ()
    assert store.read(MAIN, BTC, M.TOP_LONG_ACCOUNT, as_of=src.now - SEC)[0].at == T


def test_stale_when_exchange_stops_publishing(world):
    src, _, feed = world
    feed.run_due()
    src.publish = timedelta(days=9)
    src.now = T + H + po.GRACE - SEC
    feed.run_due()
    assert view(feed).status is OK
    src.now += SEC
    assert view(feed).status is STALE and view(feed, Group.FUNDING).status is OK


def test_gap_reported_retried_and_repaired(world):
    src, store, feed = world
    hole = T - 100 * H
    src.absent = {hole}
    feed.run_due()
    assert view(feed).status is INVALID and view(feed).missing == 1
    assert hole not in store.times(MAIN, BTC, M.OPEN_INTEREST)
    src.absent, src.now = set(), src.now + 31 * MIN + po.GAP_RETRY
    feed.run_due()
    assert view(feed).status is OK
    p = store.read(MAIN, BTC, M.OPEN_INTEREST, as_of=src.now, at=hole)[0]
    assert p.available_at == src.now  # vá muộn: không giả là đã biết từ trước


def test_off_more_than_30_days_hole_stays_but_recent_usable(world):
    src, store, feed = world
    feed.run_due()
    src.now += timedelta(days=40)
    assert feed.run_due() == 5  # không bị sàn từ chối vì hỏi quá xa
    v = view(feed)
    assert v.last_at == T + timedelta(days=40) and v.status is OK and v.missing == 0
    oi = store.times(MAIN, BTC, M.OPEN_INTEREST)
    assert max(b - a for a, b in zip(oi, oi[1:], strict=False)) > timedelta(days=10)  # không bịa
    assert view(feed, Group.FUNDING).status is OK  # funding lấy lại được đủ


def test_funding_interval_from_exchange_and_change(world, caplog):  # 1-C16
    src, _, feed = world
    feed.run_due()
    assert feed.expected(BTC, Group.FUNDING, T) == T.replace(hour=0)
    src.hours, src.now = 4, T + 4 * H
    feed.run_due()
    assert feed.intervals[BTC] == 4 * H
    assert feed.expected(BTC, Group.FUNDING, src.now) == T.replace(hour=8)
    assert view(feed, Group.FUNDING).last_at == T.replace(hour=8)
    assert [r.hours for r in caplog.records if "chu kỳ" in r.msg] == [4]


@pytest.mark.parametrize("hours", [3, None, True])
def test_unknown_interval_is_not_guessed(world, hours):
    src, _, feed = world
    src.hours = hours
    assert feed.run_due() == 0 and view(feed, Group.FUNDING).error == "BAD_FUNDING_INTERVAL"
    src.funding_info = lambda: []
    src.now += H
    assert feed.run_due() == 0 and view(feed).error == "FUNDING_INTERVAL_UNKNOWN"


def test_revision_and_bad_row_visible(world):
    src, store, feed = world
    feed.run_due()
    src.override = {("OPEN_INTEREST", T): {"sumOpenInterest": "7"},
                    ("GLOBAL_ACCOUNT", T + H): {"longShortRatio": "0.3"}}
    src.now = T + H + 5 * MIN
    feed.run_due()
    assert store.read(MAIN, BTC, M.OPEN_INTEREST, as_of=src.now, at=T)[0].value == 7
    v = view(feed, Group.GLOBAL_ACCOUNT)
    assert v.last_at == T and v.error == "RATIO_MISMATCH×1"


def test_error_backoff_and_no_leak(world):
    src, _, feed = world
    src.error, waits = RuntimeError("bí mật"), []
    for _ in range(6):
        assert feed.run_due() == 0
        waits.append((feed._retry_at - src.now) / MIN)
        n, src.now = len(src.calls), feed._retry_at - SEC
        assert feed.run_due() == 0 and len(src.calls) == n  # chưa tới giờ → không gửi gì
        src.now += SEC
    assert waits == [1, 2, 4, 8, 15, 15] and view(feed).error == "RuntimeError"
    src.error = None
    assert feed.run_due() == 5 and view(feed).error is None


def test_restart_knows_saved_data(world):
    src, store, feed = world
    feed.run_due()
    src.error = RuntimeError()
    again = PositioningFeed(src, store, MAIN, (BTC,), clock=lambda: src.now)
    again.run_due()
    assert view(again).last_at == T and view(again).status is OK


def test_api(world, pg_repo):
    src, _, feed = world
    src.override = {("OPEN_INTEREST", T - 24 * H): {"sumOpenInterest": "100000"}}
    feed.run_due()
    feed.start = feed.stop = lambda: None
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(pg_repo, cfg, binance_env="TESTNET", clock=lambda: src.now, positioning=feed)
    get = "/api/market/positioning"
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get(get, params={"symbol": BTC}).status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        a = c.get(get, params={"symbol": BTC}).json()
        e = c.get(get, params={"symbol": "ETHUSDT"}).json()
    assert a["funding_rate"] == "-0.00000905" and a["funding_interval_hours"] == 8
    assert a["funding_unusual"] is False and a["global_long"] == "0.7455"
    assert Decimal(a["oi_change_24h"]) == Decimal("0.160931")  # 116093,125 / 100000 − 1
    assert e["open_interest"] is None and e["oi_change_24h"] is None and e["groups"] == []
