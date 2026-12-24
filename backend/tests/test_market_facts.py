"""ING-06 (bộ lọc sàn, case 1-C15) + ING-13 (chênh lệch mỗi phút)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, SourceStatus
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.symbol_rules import RulesError, parse_rules
from crypto_trading.ingestion import rules_feed as rf
from crypto_trading.ingestion import spread as sp
from crypto_trading.ingestion.live import MAX_LAG, LivePrices, Quote
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ingestion.spread import SpreadRecorder
from crypto_trading.storage.market_facts import RulesStore, SpreadMinute, SpreadStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_candles import T

FIX = Path(__file__).resolve().parents[2] / "binance_gateway/tests/fixtures"
MAIN, TEST = BinanceEnv.MAINNET, BinanceEnv.TESTNET
# exchangeInfo thật, lưu 2026-12-15 (chỉ BTCUSDT + ETHUSDT).
INFO = {e: json.loads((FIX / f"exchange_info_{e.value.lower()}_2026-12-15.json").read_text())
        for e in (MAIN, TEST)}
BTC = "BTCUSDT"
OK, STALE, MISSING, INVALID = (SourceStatus.HEALTHY, SourceStatus.STALE, SourceStatus.MISSING,
                               SourceStatus.INVALID)


def rules(env=MAIN, symbol=BTC):
    return parse_rules(INFO[env], symbol)


def change(info, fn, symbol=BTC):
    x = copy.deepcopy(info)
    fn(next(s for s in x["symbols"] if s["symbol"] == symbol))
    return x


def setf(ftype, key, value):
    def fn(s):
        next(f for f in s["filters"] if f["filterType"] == ftype)[key] = value
    return fn


# --- đọc bộ lọc ----------------------------------------------------------------------------------


def test_real_rules_hand_checked_and_env_differ():
    m, t = rules(MAIN), rules(TEST)
    assert (m.tick_size, m.step_size, m.min_qty, m.market_max_qty) == (
        Decimal("0.1"), Decimal("0.001"), Decimal("0.001"), Decimal(120))
    assert (m.percent_up, m.percent_down, m.max_orders) == (Decimal("1.03"), Decimal("0.97"), 200)
    assert t.step_size == Decimal("0.0001") and t.max_orders == 10000
    assert m.problem is None and t.problem is None
    assert {"step_size", "min_qty", "max_orders"} <= set(m.changed_from(t))


def drop_filter(ftype):
    return lambda s: s.update(filters=[f for f in s["filters"] if f["filterType"] != ftype])


@pytest.mark.parametrize("fn,code", [
    (lambda s: s.update(symbol="XXX"), "SYMBOL_NOT_LISTED"),
    (lambda s: s["filters"].append(dict(s["filters"][0])), "FILTER_DUPLICATED"),
    (setf("PRICE_FILTER", "tickSize", 0.1), "BAD_NUMBER"),
    (setf("PRICE_FILTER", "tickSize", "abc"), "BAD_NUMBER"),
    (setf("PRICE_FILTER", "tickSize", "0"), "BAD_RULES"),
    (setf("LOT_SIZE", "stepSize", "NaN"), "BAD_RULES"),
    (setf("LOT_SIZE", "minQty", "9999"), "BAD_RULES"),
    (setf("PERCENT_PRICE", "multiplierUp", "0.9"), "BAD_RULES"),
    (setf("MAX_NUM_ORDERS", "limit", 0), "BAD_RULES"),
    (lambda s: s.pop("triggerProtect"), "BAD_RULES"),
    *[(drop_filter(f), "BAD_RULES") for f in ("PRICE_FILTER", "LOT_SIZE", "MARKET_LOT_SIZE",
                                              "MIN_NOTIONAL", "PERCENT_PRICE", "MAX_NUM_ORDERS")]])
def test_bad_rules_never_guessed(fn, code):
    with pytest.raises(RulesError, match=code):
        parse_rules(change(INFO[MAIN], fn), BTC)


@pytest.mark.parametrize("fn,problem", [
    (lambda s: s.update(status="SETTLING"), "STATUS_SETTLING"),
    (lambda s: s.update(status="TRADING_HALT"), "STATUS_TRADING_HALT"),
    (lambda s: s.update(contractType="CURRENT_QUARTER"), "NOT_USDT_PERPETUAL"),
    (lambda s: s["orderTypes"].remove("STOP_MARKET"), "ORDER_TYPE_MISSING")])
def test_problem_blocks_symbol(fn, problem):
    assert parse_rules(change(INFO[MAIN], fn), BTC).problem == problem


# --- lưu phiên bản + theo dõi --------------------------------------------------------------------


class Src:
    def __init__(self, env):
        self.info, self.calls, self.error = INFO[env], 0, None

    def exchange_info(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.info


class Now:
    t = T

    def __call__(self):
        return self.t


@pytest.fixture
def world(pg_repo):
    now, src = Now(), {TEST: Src(TEST), MAIN: Src(MAIN)}
    store = RulesStore(pg_repo)
    return now, src, store, RulesFeed(src, store, (BTC, "ETHUSDT"), clock=now)


def at(feed, env=MAIN, symbol=BTC):
    return next(v for v in feed.views(symbol) if v.env is env)


def test_versions_only_when_changed_and_point_in_time(pg_repo):
    st, r = RulesStore(pg_repo), rules()
    assert st.save(MAIN, r, T) is None
    assert st.save(MAIN, r, T + rf.EVERY) == []
    new = parse_rules(change(INFO[MAIN], setf("LOT_SIZE", "stepSize", "0.002")), BTC)
    later = T + timedelta(days=1)
    assert st.save(MAIN, new, later) == ["step_size"]
    assert st.last(MAIN, BTC) == (new, later)
    assert st.last(MAIN, BTC, as_of=later - timedelta(seconds=1)) == (r, T)
    assert st.last(MAIN, BTC, as_of=T - timedelta(seconds=1)) is None
    assert st.last(TEST, BTC) is None  # không trộn môi trường
    assert st.save(MAIN, r, later) == ["step_size"]  # đổi về như cũ vẫn là một lần đổi


def test_feed_hourly_and_views(world):
    now, src, _, feed = world
    assert at(feed).status is MISSING
    assert feed.run_due() == 2 and at(feed).status is OK
    assert at(feed, TEST).rules.step_size == Decimal("0.0001")
    now.t += rf.EVERY - timedelta(seconds=1)
    assert feed.run_due() == 0 and src[MAIN].calls == 1
    now.t += timedelta(seconds=1)
    assert feed.run_due() == 2 and at(feed).known_since == T and at(feed).checked_at == now.t


def test_change_is_logged_and_dated(world, caplog):
    now, src, _, feed = world
    feed.run_due()
    src[MAIN].info = change(INFO[MAIN], setf("MIN_NOTIONAL", "notional", "100"))
    now.t += rf.EVERY
    feed.run_due()
    v = at(feed)
    assert v.status is OK and v.rules.min_notional == 100 and v.known_since == now.t
    assert [r.fields for r in caplog.records if r.msg == "sàn đổi bộ lọc"] == ["min_notional"]


def test_halted_and_delisted_symbol(world):  # 1-C15
    now, src, _, feed = world
    feed.run_due()
    src[MAIN].info = change(INFO[MAIN], lambda s: s.update(status="TRADING_HALT"))
    now.t += rf.EVERY
    feed.run_due()
    assert (at(feed).status, at(feed).error) == (INVALID, "STATUS_TRADING_HALT")
    assert at(feed, TEST).status is OK and at(feed, symbol="ETHUSDT").status is OK
    src[MAIN].info = change(INFO[MAIN], lambda s: s.update(symbol="XXX"))
    now.t += rf.EVERY
    feed.run_due()
    assert (at(feed).status, at(feed).error) == (INVALID, "SYMBOL_NOT_LISTED")
    src[MAIN].info = INFO[MAIN]
    now.t += rf.EVERY
    feed.run_due()
    assert at(feed).status is OK and at(feed).error is None


def test_one_exchange_down_backs_off_other_unaffected(world):
    now, src, _, feed = world
    feed.run_due()
    src[TEST].error = RuntimeError("https://bí-mật")
    now.t += rf.EVERY
    waits = []
    for _ in range(6):
        feed.run_due()
        waits.append((feed._next[TEST] - now.t).total_seconds() / 60)
        now.t = feed._next[TEST]
    assert waits == [1, 2, 4, 8, 15, 15]
    assert src[MAIN].calls == 2  # sàn đứng SAU sàn lỗi vẫn được đọc đúng hạn
    assert at(feed, TEST).status is OK  # đọc lần cuối chưa quá 2 giờ
    now.t = T + rf.STALE_AFTER + timedelta(seconds=1)
    assert at(feed, TEST).status is STALE and at(feed, TEST).rules is not None


def test_delisting_date_of_every_pair(world):  # MAN-04
    now, src, _, feed = world
    assert feed.ends_at(MAIN, "SOLUSDT") == (False, None)
    base = {"contractType": "PERPETUAL", "deliveryDate": 4133404800000}
    gone = datetime(2026, 12, 30, 9, tzinfo=UTC)
    src[MAIN].info = {**src[MAIN].info, "symbols": [
        *src[MAIN].info["symbols"], {"symbol": "SOLUSDT", **base},
        {"symbol": "XAUUSDT", **base, "contractType": "TRADIFI_PERPETUAL"},
        {"symbol": "BYEUSDT", **base, "deliveryDate": int(gone.timestamp() * 1000)},
        {"symbol": "BTCUSDT_261225", **base, "contractType": "CURRENT_QUARTER"},
        {"symbol": "ODDUSDT", **base, "deliveryDate": "x"}, {"symbol": "NODATE"}, 5]}
    feed.run_due()
    assert [feed.ends_at(MAIN, s) for s in ("SOLUSDT", "XAUUSDT", "BYEUSDT")] \
        == [(True, None), (True, None), (True, gone)]
    # Không rõ thì là "không biết", không phải "không bị gỡ".
    for s in ("BTCUSDT_261225", "ODDUSDT", "NODATE", "LAUSDT"):
        assert feed.ends_at(MAIN, s) == (False, None)
    assert feed.ends_at(TEST, "BYEUSDT") == (False, None)
    src[MAIN].error = RuntimeError()
    now.t += rf.STALE_AFTER
    feed.run_due()
    assert feed.ends_at(MAIN, "BYEUSDT") == (True, gone)
    now.t += timedelta(seconds=1)
    assert feed.ends_at(MAIN, "BYEUSDT") == (False, None)


def test_restart_shows_saved_rules_but_not_healthy(world):
    now, src, store, feed = world
    feed.run_due()
    for s in src.values():
        s.error = RuntimeError()
    again = RulesFeed(src, store, (BTC, "ETHUSDT"), clock=now)
    again.run_due()
    v = at(again)
    assert v.rules == rules() and v.known_since == T and v.status is MISSING


# --- chênh lệch mỗi phút -------------------------------------------------------------------------


def q(t, bid="100", ask="100.01"):
    return Quote(t, Decimal(bid), Decimal(ask))


def minute(t, **kw):
    v = {"symbol": BTC, "minute": t.replace(second=0), "samples": 2,
         "spread_bps_avg": Decimal(1), "spread_bps_median": Decimal(1),
         "spread_bps_max": Decimal(2), "bid": Decimal(100), "ask": Decimal("100.01")}
    return SpreadMinute(**v | kw)


class Mem:
    def __init__(self):
        self.rows, self.fail = [], False

    def write(self, env, rows, at):
        if self.fail:
            raise OperationalError("x", {}, Exception())
        self.rows += [(env, r) for r in rows]


def test_minute_hand_computed():
    now, mem = Now(), Mem()
    rec = SpreadRecorder(mem, MAIN, clock=now)
    # bps: 0,02/99,99 = 2,0002; 0,04/99,98 = 4,0008; 0,12/99,94 = 12,007204 (× 10.000)
    for s, bid, ask in ((0, "99.98", "100.00"), (30, "99.96", "100.00"), (59, "99.88", "100.00")):
        rec.add(BTC, q(T + timedelta(seconds=s), bid, ask))
    now.t = T + sp.MINUTE + sp.SETTLE - timedelta(seconds=1)
    assert rec.flush() == 0
    now.t += timedelta(seconds=1)
    assert rec.flush() == 1 and rec.flush() == 0
    ((env, r),) = mem.rows
    assert env is MAIN and (r.minute, r.samples) == (T, 3)
    assert (r.spread_bps_avg, r.spread_bps_median, r.spread_bps_max) == (
        Decimal("6.002735"), Decimal("4.000800"), Decimal("12.007204"))
    assert (r.bid, r.ask) == (Decimal("99.88"), Decimal("100.00"))


def test_empty_minute_has_no_row_and_symbols_separate():
    now, mem = Now(), Mem()
    rec = SpreadRecorder(mem, MAIN, clock=now)
    rec.add(BTC, q(T))
    rec.add("ETHUSDT", q(T))
    rec.add(BTC, q(T + 3 * sp.MINUTE))
    now.t = T + timedelta(minutes=10)
    assert rec.flush() == 3
    assert [(r.symbol, r.minute) for _, r in mem.rows] == [
        (BTC, T), ("ETHUSDT", T), (BTC, T + 3 * sp.MINUTE)]


def test_db_down_keeps_then_writes_and_caps(monkeypatch):
    now, mem = Now(), Mem()
    rec = SpreadRecorder(mem, MAIN, clock=now)
    monkeypatch.setattr(sp, "MAX_PENDING", 3)
    mem.fail = True
    for i in range(5):
        rec.add(BTC, q(T + i * sp.MINUTE))
    now.t = T + timedelta(minutes=30)
    assert rec.flush() == 0
    mem.fail = False
    assert rec.flush() == 3
    assert [r.minute for _, r in mem.rows] == [T + i * sp.MINUTE for i in (2, 3, 4)]


def test_stale_quotes_not_recorded():
    from tests.test_live import DEPTH, D
    from tests.test_live import Now as LiveNow
    got, now = [], LiveNow(DEPTH["E"])
    p = LivePrices((BTC,), clock=now, on_quote=lambda s, x: got.append((s, x.bid)))
    p.handle(D, DEPTH)
    now.t += MAX_LAG + timedelta(seconds=1)
    p.handle(D, DEPTH)  # sàn phát lại tin cũ
    assert got == [(BTC, Decimal("45795.40"))]


def test_store_no_overwrite_and_weighted_summary(pg_repo):
    st = SpreadStore(pg_repo)
    st.write(MAIN, [], T)
    st.write(MAIN, [minute(T, samples=1, spread_bps_avg=Decimal(1)),
                    minute(T + sp.MINUTE, samples=3, spread_bps_avg=Decimal(5),
                           spread_bps_max=Decimal(9))], T)
    st.write(MAIN, [minute(T, samples=99)], T)  # khởi động lại giữa phút → giữ dòng đầu
    st.write(TEST, [minute(T, spread_bps_max=Decimal(500))], T)
    s = st.summary(MAIN, BTC, now=T + 5 * sp.MINUTE, window=timedelta(hours=1))
    assert (s.minutes, s.samples, s.avg_bps, s.max_bps) == (2, 4, Decimal(4), Decimal(9))
    s = st.summary(MAIN, BTC, now=T + timedelta(hours=3), window=timedelta(hours=1))
    assert (s.minutes, s.samples, s.avg_bps, s.max_bps) == (0, 0, None, None)


def test_api_rules_and_spread(pg_repo, world):
    now, _, _, feed = world
    feed.run_due()
    feed.start = feed.stop = lambda: None
    SpreadStore(pg_repo).write(MAIN, [minute(T - sp.MINUTE)], T)
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(pg_repo, cfg, binance_env="TESTNET", clock=now, rules_feed=feed)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get("/api/market/rules", params={"symbol": BTC}).status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        r = {x["env"]: x for x in c.get("/api/market/rules", params={"symbol": BTC}).json()}
        s = c.get("/api/market/spread", params={"symbol": BTC}).json()
    assert r["MAINNET"]["status"] == "HEALTHY" and r["MAINNET"]["rules"]["step_size"] == "0.001"
    assert r["TESTNET"]["rules"]["step_size"] == "0.0001"
    assert (s["window_minutes"], s["minutes"], s["max_bps"]) == (60, 1, "2")
