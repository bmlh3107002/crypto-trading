"""ING-04: vòng nạp nến — đến hạn, không gọi thừa, lùi khi lỗi, trạng thái theo giờ hiện tại."""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from crypto_trading.api.app import create_app
from crypto_trading.api.main import build_monitors
from crypto_trading.common.enums import BinanceEnv, SafetyState, SourceStatus, Timeframe
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ingestion import candle_feed as cf
from crypto_trading.ingestion.candle_feed import CandleFeed, SeriesState, classify, expected_open
from crypto_trading.ops.key_monitor import binance_guard
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.candles import CandleStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_candles import FakeBinance, H, S, T

OK, STALE, MISSING, INVALID = (SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING,
                               SourceStatus.INVALID)
SEC = timedelta(seconds=1)


def test_expected_open():
    assert expected_open(T, Timeframe.H1) == T - H  # đúng lúc đóng
    assert expected_open(T - SEC, Timeframe.H1) == T - 2 * H
    assert expected_open(T, Timeframe.H4) == T.replace(hour=0)
    assert expected_open(T, Timeframe.D1) == T.replace(hour=0) - timedelta(days=1)


@pytest.mark.parametrize("last,missing,now,want", [
    (None, 0, T, MISSING), (T - H, 0, T, OK), (T - 2 * H, 0, T, OK),  # vừa đóng, trong GRACE
    (T - 2 * H, 0, T + cf.GRACE - SEC, OK), (T - 2 * H, 0, T + cf.GRACE, STALE),
    (T - H, 1, T, INVALID), (T - 9 * H, 1, T, STALE)])
def test_classify(last, missing, now, want):
    assert classify(SeriesState(last, missing), Timeframe.H1, now) is want


@pytest.fixture
def store(pg_repo):
    return CandleStore(pg_repo)


def make(src, store, **kw):
    return CandleFeed(src, store, series=(S,), history=20 * H, clock=lambda: src.now, **kw)


def view(feed):
    return feed.views[0]


def test_first_run_then_only_when_candle_closes(store):
    src = FakeBinance(now=T + timedelta(minutes=10))
    feed = make(src, store)
    assert view(feed).status is MISSING
    assert feed.run_due() == 1 and view(feed).status is OK
    n = len(src.calls)
    for minutes in (11, 30, 59):  # chưa có nến mới → không gửi request nào
        src.now = T + timedelta(minutes=minutes)
        assert feed.run_due() == 0
    src.now = T + H + cf.SETTLE - SEC
    assert feed.run_due() == 0 and len(src.calls) == n
    src.now = T + H + cf.SETTLE
    assert feed.run_due() == 1 and view(feed).last_open == T - H and feed._seen
    assert view(feed).status is OK and view(feed).missing == 0  # đang chờ ≠ thiếu
    src.now += 5 * SEC
    assert feed.run_due() == 1 and view(feed).last_open == T and not feed._seen
    assert feed.run_due() == 0


def test_fast_local_clock_retries_until_candle_exists(store):
    # Giờ máy nhanh 30 s: lần đầu sàn chưa đóng nến → tick sau thử lại, không đợi cả giờ.
    src = FakeBinance(now=T + timedelta(minutes=10))
    skew = timedelta(0)
    feed = CandleFeed(src, store, series=(S,), history=20 * H, clock=lambda: src.now + skew)
    feed.run_due()
    skew, src.now = 30 * SEC, T + H - 10 * SEC
    assert feed.run_due() == 1 and view(feed).last_open == T - H
    src.now = T + H + cf.SETTLE - SEC  # giờ sàn chưa đủ, dù giờ máy đã đủ
    assert feed.run_due() == 1 and view(feed).last_open == T - H and not feed._seen
    src.now += SEC
    assert feed.run_due() == 1 and view(feed).last_open == T - H
    assert feed.run_due() == 1 and view(feed).last_open == T


def test_kick_fetches_closed_candle_before_the_next_tick(store, monkeypatch):
    monkeypatch.setattr(cf, "SETTLE", timedelta(0))  # chờ thật 0,5 giây thay vì 15,5
    monkeypatch.setattr(cf, "CONFIRM", 0.01)
    src = FakeBinance(now=T + 20 * SEC)
    feed = make(src, store)
    feed.start()

    def until(open_time):
        end = time.monotonic() + 5  # nhỏ hơn TICK: chỉ có thể nhờ kick
        while view(feed).last_open != open_time:
            assert time.monotonic() < end
            time.sleep(0.01)
    until(T - H)
    src.now = T + H + 16 * SEC
    feed.kick()
    until(T)
    started = time.monotonic()
    feed.stop()
    assert not feed._thread.is_alive() and time.monotonic() - started < 2


def test_loop_waits_for_the_exchange_to_settle_after_a_kick(store, monkeypatch):
    src, waits = FakeBinance(now=T + 60 * SEC), []
    feed = make(src, store)
    monkeypatch.setattr(feed, "run_due", lambda: waits.append("run") or 0)

    class Wake:
        kicked = [False, True, True]

        def wait(self, s):
            waits.append(("wake", s))
            feed._seen = {S: ["x"]}
            return self.kicked.pop(0)

        def clear(self):
            waits.append("clear")

    class Stop:
        def is_set(self):
            return len(feed._wake.kicked) == 0

        def wait(self, s):
            waits.append(("settle", s))
    feed._wake, feed._stop = Wake(), Stop()
    feed._loop()
    # Báo thêm trong lúc chờ được gộp: xóa cờ SAU khi chờ, trước khi nạp.
    assert waits == ["run", ("wake", 15.0), "run", ("wake", 5.0), ("settle", 15.5), "clear",
                     "run", ("wake", 5.0), ("settle", 15.5), "clear"]


def test_dead_thread_becomes_stale(store):
    src = FakeBinance(now=T)
    feed = make(src, store)
    feed.run_due()
    src.now = T + 2 * H
    assert view(feed).status is STALE


def test_restart_reads_db_before_network(store):
    src = FakeBinance(now=T + 60 * SEC)
    make(src, store).run_due()
    down = FakeBinance(now=T + 60 * SEC)
    down.fail_on_call = 1
    feed = make(down, store)
    assert feed.run_due() == 0
    v = view(feed)
    assert v.last_open == T - H and v.status is OK and v.error == "RuntimeError"


def test_error_backoff_doubles_caps_and_recovers(store):
    src = FakeBinance(now=T)
    feed = make(src, store)
    waits = []
    for i in range(1, 8):
        src.fail_on_call = i
        assert feed.run_due() == 0
        waits.append((feed._retry_at - src.now).total_seconds())
        src.now = feed._retry_at - SEC
        assert feed.run_due() == 0 and len(src.calls) == i  # chưa tới giờ → không gửi
        src.now = feed._retry_at
    assert waits == [30, 60, 120, 240, 480, 900, 900]
    src.fail_on_call = None
    assert feed.run_due() == 1 and view(feed).error is None and feed._failures == 0


def test_gap_is_invalid_and_retried_hourly(store):
    # H4: trong 1 giờ không có nến mới → request thứ hai chỉ có thể là do đến lượt vá.
    h4 = cf.Series(BinanceEnv.MAINNET, "BTCUSDT", Timeframe.H4)
    base = T.replace(hour=4)
    src = FakeBinance(now=base + timedelta(minutes=1), first=base - 80 * H, tf=Timeframe.H4)
    src.absent = {base - 12 * H}
    feed = CandleFeed(src, store, series=(h4,), history=60 * H, clock=lambda: src.now)
    feed.run_due()
    assert view(feed).status is INVALID and view(feed).missing == 1
    n, src.absent = len(src.calls), set()
    src.now += cf.GAP_RETRY - SEC
    assert feed.run_due() == 0 and len(src.calls) == n
    src.now += SEC
    assert feed.run_due() == 1 and view(feed).status is OK and view(feed).missing == 0


def test_db_error_does_not_leak_or_crash(store, monkeypatch):
    def boom(*a, **k):
        raise OperationalError("INSERT bí mật", {}, Exception("đĩa đầy"))
    src = FakeBinance(now=T)
    feed = make(src, store)
    monkeypatch.setattr(store, "ingest", boom)
    assert feed.run_due() == 0 and view(feed).error == "OperationalError"
    monkeypatch.setattr(store, "bounds", boom)
    feed2 = make(src, store)
    assert feed2.run_due() == 0 and view(feed2).status is MISSING


def test_418_halts_and_sends_nothing_more(store, pg_repo):  # 1-C10
    from binance_gateway.client import BinanceReadClient
    from binance_gateway.clock import ServerClock

    safety, calls, now = SafetySupervisor(pg_repo, "safety-1"), [], [T]

    def h(req):
        calls.append(req.url.path)
        return httpx.Response(418, json={"code": -1003})
    client = BinanceReadClient("https://fapi.binance.com", guard=binance_guard(safety),
                               server_clock=ServerClock(lambda: now[0]), clock=lambda: now[0],
                               transport=httpx.MockTransport(h))
    feed = CandleFeed(client, store, clock=lambda: now[0], close=client.close)
    for _ in range(4):
        feed.run_due()
        now[0] += cf.MAX_RETRY
    assert calls == ["/fapi/v1/time"] and safety.state is SafetyState.HALTED
    assert feed.views[0].error == "IP_BANNED"
    feed.stop()


@pytest.mark.parametrize("benv", list(BinanceEnv))
def test_market_source_is_always_mainnet_public(benv, sqlite_file_repo):  # DEC-12
    safety = SafetySupervisor(sqlite_file_repo, "safety-1")
    m = build_monitors({}, benv, safety, timedelta(seconds=1), sqlite_file_repo)
    clock, feed = m.clock, m.candles
    assert feed._source.base_url == "https://fapi.binance.com"
    assert {s.env for s in feed._series} == {BinanceEnv.MAINNET} and len(feed._series) == 6
    # Cùng host → cùng guard; khác host → guard riêng, nhưng vẫn HALT khi 418.
    assert (feed._source.guard is clock._fapi.guard) == (benv is BinanceEnv.MAINNET)
    feed._source.guard.after_response(418, {})
    assert safety.state is SafetyState.HALTED


def test_thread_and_status_api(store, pg_repo):
    src = FakeBinance(now=T)
    closed = []
    feed = make(src, store, close=lambda: closed.append(1))
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(pg_repo, cfg, binance_env="TESTNET", candle_feed=feed)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        deadline = datetime.now() + timedelta(seconds=5)
        while (s := c.get("/api/status").json())["market_data"] == "NONE":
            assert datetime.now() < deadline
        (v,) = s["candle_sources"]
        assert s["market_data"] == "BINANCE" and s["binance_env"] == "TESTNET"
        assert (v["symbol"], v["timeframe"], v["status"], v["missing"]) == (
            "BTCUSDT", "1h", "HEALTHY", 0)
    assert closed == [1] and not feed._thread.is_alive()


def test_market_data_none_until_every_series_has_data(store, pg_repo):
    src = FakeBinance(now=T)
    other = cf.Series(BinanceEnv.MAINNET, "ETHUSDT", Timeframe.H1)
    feed = CandleFeed(src, store, series=(S, other), history=5 * H, clock=lambda: src.now)
    src.fail_on_call = 2
    feed.run_due()
    feed.start = feed.stop = lambda *a: None
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(pg_repo, cfg, binance_env="TESTNET", candle_feed=feed)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        s = c.get("/api/status").json()
    assert s["market_data"] == "NONE"
    assert [v["status"] for v in s["candle_sources"]] == ["HEALTHY", "MISSING"]
