"""ANA-02 (case 3-C11..C13): kết quả phân tích mới nhất, kèm trạng thái tại lúc hỏi."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from crypto_trading.analysts.technical import ANALYST, VERSION
from crypto_trading.api.analysis import router
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage.job_log import JobLogStore
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_technical import NOW, H, T, run, walk

MIN = timedelta(minutes=1)


class Rig:
    def __init__(self, repo):
        self.jobs, self.now, self.n = JobLogStore(repo), NOW, 0
        app = FastAPI()
        app.include_router(router(self.jobs, lambda: self.now))
        self.client = TestClient(app)

    def save(self, result, *, state=JobState.SUCCEEDED, job_type=ANALYST, version=VERSION):
        self.n += 1
        ok = state is JobState.SUCCEEDED
        assert self.jobs.write(JobRow(f"j{self.n}", f"e{self.n}", job_type, version, state, 1,
                                      self.now, None if ok else "X", result if ok else None))

    def get(self, symbol="BTCUSDT"):
        r = self.client.get("/api/analysis/technical", params={"symbol": symbol})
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


def test_unknown_pair_is_refused(x):
    assert x.client.get("/api/analysis/technical?symbol=DOGEUSDT").status_code == 422


def test_running_app_needs_login(pg_repo):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=())
    path = "/api/analysis/technical?symbol=BTCUSDT"
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get(path).status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        assert c.get(path).json()["status"] == "MISSING"
