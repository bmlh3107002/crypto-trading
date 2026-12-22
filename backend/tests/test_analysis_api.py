"""ANA-02, REG-01, EVT-01, POS-01, NWS-01 (case 3-C11..C13): kết quả phân tích mới nhất, kèm trạng
thái tại lúc hỏi."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from crypto_trading.analysts import event, news, positioning, regime
from crypto_trading.analysts.technical import ANALYST, VERSION
from crypto_trading.api.analysis import router
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.official import NewsStore
from tests import test_event, test_news_analyst, test_positioning_analyst, test_regime
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_technical import NOW, H, T, run, walk

MIN = timedelta(minutes=1)


class Rig:
    def __init__(self, repo):
        self.jobs, self.now, self.n = JobLogStore(repo), NOW, 0
        app = FastAPI()
        app.include_router(router(self.jobs, NewsStore(repo), lambda: self.now))
        self.client = TestClient(app)

    def save(self, result, *, state=JobState.SUCCEEDED, job_type=ANALYST, version=VERSION):
        self.n += 1
        ok = state is JobState.SUCCEEDED
        assert self.jobs.write(JobRow(f"j{self.n}", f"e{self.n}", job_type, version, state, 1,
                                      self.now, None if ok else "X", result if ok else None))

    def get(self, symbol="BTCUSDT", name="technical"):
        r = self.client.get(f"/api/analysis/{name}", params={"symbol": symbol})
        assert r.status_code == 200
        return r.json()


@pytest.fixture
def x(pg_repo):
    return Rig(pg_repo)


def out(rows=None, now=NOW, symbol="BTCUSDT"):
    return run(walk() if rows is None else rows, now).model_dump(mode="json") | {"symbol": symbol}


def test_nothing_yet_is_missing(x):
    d = x.get()
    assert (d["status"], d["features"], d["as_of"], d["bars"]) == ("MISSING", None, None, 0)


def test_result_is_shown_exactly_as_stored(x):
    x.save(out())
    d, o = x.get(), run(walk())
    assert (d["status"], d["as_of"], d["bars"], d["data_quality"], d["version"]) == (
        "HEALTHY", "2026-12-22T09:00:00Z", 500, 1, VERSION)
    assert (d["computed_at"], d["expires_at"]) == ("2026-12-22T09:00:22Z", "2026-12-22T10:02:00Z")
    f = d["features"]
    assert f["swings"][0].pop("open_time") == "2026-12-21T05:00:00Z"
    assert f["swings"][0] == {"kind": "LOW", "price": 1019.0}
    assert [h.pop("as_of") for h in f["higher"]] == ["2026-12-22T08:00:00Z", "2026-12-22T00:00:00Z"]
    assert f["higher"] == [{k: v for k, v in h.items() if k != "as_of"}
                           for h in o.features["higher"]]
    skip = ("swings", "higher", "ema50_slope_atr")
    assert {k: v for k, v in f.items() if k not in skip} == {
        k: v for k, v in o.features.items() if k not in skip}
    assert d["drivers"] == ["TREND_FLAT", "STRUCTURE_MIXED", "HIGHER_TF_NO_TREND"]


def test_good_result_turns_stale_when_it_expires(x):
    x.save(out())
    x.now = T + H + 2 * MIN - timedelta(seconds=1)
    assert x.get()["status"] == "HEALTHY"
    x.now = T + H + 2 * MIN
    d = x.get()
    assert d["status"] == "STALE" and d["features"]["close"] == 1023.27


def test_unusable_input_gives_the_reason_and_no_numbers(x):
    x.save(out())
    x.save(out(walk()[1:]))  # mới hơn, nhưng thiếu nến: không quay về kết quả cũ
    d = x.get()
    assert (d["status"], d["drivers"], d["features"], d["data_quality"]) == (
        "INVALID", ["INSUFFICIENT_HISTORY"], None, 0)
    x.now = T + 9 * H
    assert x.get()["status"] == "INVALID"


def test_unknown_higher_timeframe_has_a_reason_and_no_trend(x):
    x.save(run(walk(), higher={}).model_dump(mode="json"))
    d = x.get()
    assert (d["status"], d["quality_flags"]) == ("HEALTHY", ["HIGHER_TF_UNKNOWN"])
    assert d["features"]["higher"][0] == {
        "timeframe": "4h", "status": "MISSING", "reasons": ["NO_CANDLES"], "as_of": None,
        "trend": None, "ema20": None, "ema50": None}


def test_flags_are_passed_on(x):
    x.save(out() | {"risk_flags": ["HIGH_VOLATILITY"], "quality_flags": ["EXTREME_BAR"],
                    "data_quality": 0.5})
    d = x.get()
    assert (d["risk_flags"], d["quality_flags"], d["data_quality"]) == (
        ["HIGH_VOLATILITY"], ["EXTREME_BAR"], 0.5)


def test_latest_of_this_pair_and_this_version_only(x):
    x.save(out(now=NOW + MIN))
    x.save(out(symbol="ETHUSDT"))
    x.save(out(), version="technical-0")
    x.save(out(), job_type="KHAC")
    x.save(None, state=JobState.DEAD)
    d = x.get()
    assert (d["symbol"], d["computed_at"]) == ("BTCUSDT", "2026-12-22T09:01:22Z")
    assert x.get("ETHUSDT")["computed_at"] == "2026-12-22T09:00:22Z"
    x.save(out(now=NOW + 2 * MIN))
    assert x.get()["computed_at"] == "2026-12-22T09:02:22Z"


def save_regime(x, rows, **over):
    o = test_regime.run(rows)
    x.save(o.model_dump(mode="json") | over, job_type=regime.ANALYST, version=regime.VERSION)
    return o


def test_regime_is_its_own_result(x):
    x.save(out())
    assert x.get(name="regime")["status"] == "MISSING"  # không lấy nhầm của bản phân tích khác
    o = save_regime(x, test_regime.walk())
    d = x.get(name="regime")
    assert (d["status"], d["version"], d["bars"], d["as_of"], d["timeframe"]) == (
        "HEALTHY", "regime-2", regime.WINDOW, "2026-12-22T09:00:00Z", "1h")
    assert d["drivers"] == list(o.drivers)
    dates = ("regime_since", "direction_since")
    assert {k: v and v.replace("Z", "+00:00") if k in dates else v
            for k, v in d["features"].items()} == o.features
    assert x.get()["version"] == VERSION


def test_regime_expires_and_never_falls_back(x):
    save_regime(x, test_regime.walk())
    x.now = T + H + 2 * MIN
    assert x.get(name="regime")["status"] == "STALE"
    x.now = NOW
    save_regime(x, test_regime.walk()[1:])
    d = x.get(name="regime")
    assert (d["status"], d["features"], d["drivers"]) == (
        "INVALID", None, ["INSUFFICIENT_HISTORY"])


@pytest.mark.parametrize("name", ["technical", "regime", "positioning"])
def test_unknown_pair_is_refused(x, name):
    assert x.client.get(f"/api/analysis/{name}?symbol=DOGEUSDT").status_code == 422


@pytest.mark.parametrize("name", ["technical", "regime", "events", "positioning", "news"])
def test_running_app_needs_login(pg_repo, name):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=())
    path = f"/api/analysis/{name}?symbol=BTCUSDT"
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get(path).status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        assert c.get(path).json()["status"] == "MISSING"


# --- EVT-01 --------------------------------------------------------------------------------------

EV = test_event


def save_events(x, rows=(), **over):
    x.now = EV.NOW
    o = EV.run(rows, **over)
    x.save(o.model_dump(mode="json"), job_type=event.ANALYST, version=event.VERSION)


def events(x):
    r = x.client.get("/api/analysis/events")
    assert r.status_code == 200
    return r.json()


def test_events_missing_and_exactly_as_stored(x):
    assert (events(x)["status"], events(x)["features"]) == ("MISSING", None)
    gdp = EV.ev(EV.E.GDP, EV.PCE_AT, period="2026Q3", estimate="THIRD")
    save_events(x, [gdp])
    d = events(x)
    assert (d["status"], d["as_of"], d["expires_at"], d["version"]) == (
        "HEALTHY", "2026-12-22T12:00:27Z", "2026-12-22T13:02:00Z", event.VERSION)
    assert d["features"] == {"calendar_until": "2027-02-20T12:00:27Z", "events": [{
        "source": "BEA_CALENDAR", "key": "GDP:2026-12-23", "event": "GDP", "period": "2026Q3",
        "estimate": "THIRD", "importance": "MEDIUM", "event_at": "2026-12-23T13:30:00Z",
        "time_known": True, "block_from": "2026-12-23T13:25:00Z",
        "block_until": "2026-12-23T13:40:00Z", "phase": "AHEAD"}]}
    # Kết quả của một cặp không bao giờ hiện nhầm thành kết quả chung, và ngược lại.
    assert x.get()["status"] == "MISSING"


def test_event_phase_is_worked_out_when_asked_not_when_stored(x):
    at = EV.NOW + 30 * MIN  # khoảng chặn: 15 phút trước và sau
    save_events(x, [EV.ev(EV.E.CPI, at)])
    sec = timedelta(seconds=1)
    seen = {}
    for name, now in (("trước", at - 15 * MIN - sec), ("đầu", at - 15 * MIN),
                      ("cuối", at + 15 * MIN - sec), ("sau", at + 15 * MIN)):
        x.now = now
        d = events(x)
        assert d["status"] == "HEALTHY"
        seen[name] = d["features"]["events"][0]["phase"]
    assert seen == {"trước": "AHEAD", "đầu": "BLOCKING", "cuối": "BLOCKING", "sau": "DONE"}


def test_events_expire_and_dead_source_carries_no_list(x):
    save_events(x, [EV.ev(EV.E.CPI, EV.NOW + H)])
    x.now = EV.T + H + 2 * MIN
    d = events(x)
    assert (d["status"], len(d["features"]["events"])) == ("STALE", 1)
    save_events(x, BLS_CALENDAR=EV.LastChecks(None, True))
    d = events(x)
    assert (d["status"], d["features"], d["drivers"]) == (
        "INVALID", None, ["BLS_CALENDAR_UNKNOWN"])


# --- POS-01 --------------------------------------------------------------------------------------

PO = test_positioning_analyst


def save_positions(x, data=None, **over):
    o = PO.run(data)
    x.now = PO.NOW
    x.save(o.model_dump(mode="json") | over, job_type=positioning.ANALYST,
           version=positioning.VERSION)
    return o


def test_positions_exactly_as_stored_and_only_of_this_pair(x):
    d = x.get(name="positioning")
    assert (d["status"], d["features"], d["hours"]) == ("MISSING", None, 0)
    o = save_positions(x, PO.world(oi=(100, 104), price=(50_000, 49_000), glob=0.75))
    d = x.get(name="positioning")
    assert (d["status"], d["symbol"], d["hours"], d["version"], d["as_of"], d["expires_at"]) == (
        "HEALTHY", "BTCUSDT", 672, "positioning-1", PO.z(PO.T), PO.z(PO.T + 90 * MIN))
    assert d["features"] == o.features | {"funding_at": PO.z(PO.F_AT)}
    assert d["risk_flags"] == ["OI_UP_PRICE_DOWN"]
    assert x.get("ETHUSDT", "positioning")["status"] == "MISSING"
    assert x.get()["status"] == "MISSING"


def test_positions_expire_and_never_fall_back(x):
    save_positions(x)
    x.now = PO.T + 90 * MIN
    d = x.get(name="positioning")
    assert (d["status"], d["features"]["oi_move"]) == ("STALE", "FLAT")
    save_positions(x, PO.bad("sót kỳ funding"))
    d = x.get(name="positioning")
    assert (d["status"], d["features"], d["drivers"]) == ("INVALID", None, ["FUNDING_GAP"])


# --- NWS-01 --------------------------------------------------------------------------------------

NW = test_news_analyst


def save_news(x, rows, calendar=(), **over):
    x.now = NW.NOW
    x.save(NW.run(rows, calendar, **over).model_dump(mode="json"), job_type=news.ANALYST,
           version=news.VERSION)


def fed_news(x):
    r = x.client.get("/api/analysis/news")
    assert r.status_code == 200
    return r.json()


def test_fed_news_takes_the_text_it_was_worked_out_from(x, pg_repo):
    assert (fed_news(x)["status"], fed_news(x)["features"]) == ("MISSING", None)
    store = NewsStore(pg_repo)
    store.write(NW.S.FED_NEWS, [NW.A], NW.NOW - 5 * timedelta(seconds=1))
    save_news(x, store.latest(NW.S.FED_NEWS, as_of=NW.NOW, limit=9), [NW.on_calendar()])
    # Fed sửa bài sau lần phân tích: nhãn cũ không được đứng cạnh tiêu đề mới.
    x.now += MIN
    store.write(NW.S.FED_NEWS, [NW.NewsItem("a", "Khác", "", None, NW.T)], x.now)
    d = fed_news(x)
    assert (d["status"], d["expires_at"], d["version"], d["drivers"]) == (
        "HEALTHY", "2026-12-09T20:02:00Z", news.VERSION, ["POLICY_NEWS"])
    assert d["features"] == {"items": [{
        "key": "a", "kind": "FOMC_STATEMENT", "typical_move": "BIG", "title": NW.STATEMENT,
        "url": NW.PRESS, "published_at": "2026-12-09T19:00:00Z",
        "known_at": "2026-12-09T19:00:22Z", "hold_until": None, "holding": False}]}


def test_fed_hold_is_worked_out_when_asked(x):
    at = NW.NOW - 10 * MIN
    save_news(x, [NW.post(at=at)])
    seen = []
    for now in (at + 60 * MIN - timedelta(seconds=1), at + 60 * MIN):
        x.now = now
        (i,) = fed_news(x)["features"]["items"]
        assert (i["title"], i["url"]) == (None, None)  # kho tin không có bài: không bịa
        seen.append(i["holding"])
    assert seen == [True, False]


def test_fed_news_expires_and_dead_source_carries_no_list(x):
    save_news(x, [NW.post()])
    x.now = NW.T + H + 2 * MIN
    assert (fed_news(x)["status"], len(fed_news(x)["features"]["items"])) == ("STALE", 1)
    save_news(x, [NW.post()], FED_NEWS=NW.LastChecks(None, False))
    d = fed_news(x)
    assert (d["status"], d["features"], d["drivers"]) == ("MISSING", None, ["FED_NEWS_UNKNOWN"])
