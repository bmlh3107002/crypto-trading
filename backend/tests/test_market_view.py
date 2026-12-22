"""GĐ4 — nhận định chung (case 4-C01..4-C09): gộp năm bản phân tích, không nêu hướng."""

from __future__ import annotations

import hashlib
import random
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from crypto_trading.analysts import event, news, positioning, regime, technical
from crypto_trading.api.app import create_app
from crypto_trading.api.market_view import router
from crypto_trading.common.enums import BinanceEnv, SourceStatus
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.market_view import MarketState, MarketView
from crypto_trading.fusion.market_view import OPTIONAL, REQUIRED, VERSION, VERSIONS, build, view_at
from crypto_trading.orchestrator.jobs import JobRow, JobState
from crypto_trading.storage.job_log import JobLogStore
from tests import (
    test_event,
    test_news_analyst,
    test_positioning_analyst,
    test_regime,
    test_technical,
)
from tests.test_auth import HASH, PASSWORD, URL

BTC, ETH = "BTCUSDT", "ETHUSDT"
SEC, MIN, H = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
T = datetime(2026, 12, 22, 9, tzinfo=UTC)  # giờ đóng của nến cuối
NOW = T + 70 * SEC
EXPIRES = T + H + 2 * MIN
TEC, REG, EVT, POS, NWS = REQUIRED + OPTIONAL

FEATURES = {
    TEC: {"trend": "UP", "alignment": "PARTIAL"},
    REG: {"regime": "TREND", "direction": "UP", "near_threshold": False},
    EVT: {"events": [], "calendar_until": "x"}, POS: {"oi_move": "UP"}, NWS: {"items": []},
}


def result(name, *, at=T + 30 * SEC, symbol=BTC, status="HEALTHY", quality=1.0, **over) -> dict:
    ok = status == "HEALTHY"
    return {
        "analyst": name, "version": VERSIONS[name], "timeframe": None,
        "symbol": symbol if name in (TEC, REG, POS) else None,
        "as_of": T.isoformat(), "computed_at": at.isoformat(), "expires_at": EXPIRES.isoformat(),
        "status": status, "data_quality": quality if ok else 0,
        "features": FEATURES[name] if ok else {}, "drivers": [], "risk_flags": [],
        "quality_flags": [], "input": {}} | over


def row(name, res=None, *, at=T + 31 * SEC, job_id=None, **over) -> JobRow:
    return JobRow(job_id or f"j-{name}", f"e-{name}", name, VERSIONS[name], JobState.SUCCEEDED, 1,
                  at, None, res or result(name, **over))


def rows(**over) -> dict[str, JobRow]:
    """Đủ năm bản, tốt; ``over``: thay từng loại, ``None`` = chưa có."""
    out = {n: row(n) for n in REQUIRED + OPTIONAL} | over
    return {n: r for n, r in out.items() if r is not None}


def view(now=NOW, symbol=BTC, **over) -> MarketView:
    return build(rows(**over), symbol=symbol, now=now)


def test_five_good_inputs():
    v = view()
    assert v.usable and v.reasons == () and v.usable_at(NOW)
    assert (v.data_quality, v.expires_at, v.computed_at) == (1.0, EXPIRES, NOW)
    assert v.state == MarketState(bar_close=T, regime="TREND", recent_direction="UP",
                                  near_threshold=False, h1_trend="UP", higher_timeframes="PARTIAL")
    assert (v.risk_flags, v.quality_flags) == ((), ())
    assert [(i.analyst, i.version, i.status.value, i.job_id) for i in v.inputs] == [
        (n, VERSIONS[n], "HEALTHY", f"j-{n}") for n in (TEC, REG, EVT, POS, NWS)]


def test_state_is_copied_not_assumed():
    v = view(**{TEC: row(TEC, features={"trend": "DOWN", "alignment": "AGAINST"}),
                REG: row(REG, features={"regime": "HIGH_VOL", "direction": None,
                                        "near_threshold": True})})
    assert v.state == MarketState(bar_close=T, regime="HIGH_VOL", recent_direction=None,
                                  near_threshold=True, h1_trend="DOWN",
                                  higher_timeframes="AGAINST")


def test_never_says_which_way_to_trade():
    """DEC-31. Thêm trường nào vào đây là đổi quyết định của người dùng, không chỉ đổi code."""
    assert set(MarketView.model_fields) == {
        "view_id", "version", "symbol", "computed_at", "expires_at", "usable", "reasons",
        "data_quality", "state", "risk_flags", "quality_flags", "inputs"}
    assert set(MarketState.model_fields) == {
        "bar_close", "regime", "recent_direction", "near_threshold", "h1_trend",
        "higher_timeframes"}


# --- 4-C01: thiếu bản bắt buộc -------------------------------------------------------------------

BROKEN = {
    "chưa có": (lambda n: None, "MISSING"),
    "đầu vào thiếu": (lambda n: row(n, status="MISSING"), "MISSING"),
    "đầu vào cũ": (lambda n: row(n, status="STALE"), "STALE"),
    "đầu vào hỏng": (lambda n: row(n, status="INVALID"), "INVALID"),
    "hết hạn đúng lúc này": (lambda n: row(n, expires_at=NOW.isoformat()), "STALE"),
}


def test_required_and_optional_are_the_ones_the_user_chose():
    assert (set(REQUIRED), set(OPTIONAL)) == (
        {"TECHNICAL", "REGIME", "EVENT"}, {"POSITIONING", "NEWS"})  # DEC-32


@pytest.mark.parametrize("name", REQUIRED)
@pytest.mark.parametrize("how", BROKEN)
def test_without_a_required_input_there_is_no_view(name, how):
    make, status = BROKEN[how]
    v = view(**{name: make(name)})
    assert (v.usable, v.reasons, v.state, v.expires_at, v.data_quality) == (
        False, (f"{name}:{status}",), None, None, 0)
    assert not v.usable_at(NOW)
    assert next(i for i in v.inputs if i.analyst == name).status.value == status


def test_every_missing_required_input_is_named_and_no_flag_is_carried():
    v = view(**{TEC: None, EVT: row(EVT, status="STALE"), REG: row(REG, risk_flags=["X"]),
                NWS: row(NWS, quality_flags=["Y"], quality=0.5)})
    assert v.reasons == ("TECHNICAL:MISSING", "EVENT:STALE")
    # Danh sách rủi ro lúc thiếu dữ liệu dễ bị đọc là "chỉ có chừng này rủi ro".
    assert (v.risk_flags, v.quality_flags) == ((), ())


def test_nothing_at_all():
    v = build({}, symbol=BTC, now=NOW)
    assert v.reasons == ("TECHNICAL:MISSING", "REGIME:MISSING", "EVENT:MISSING")
    assert all(i.job_id is None and i.as_of is None for i in v.inputs) and len(v.inputs) == 5


# --- 4-C02: thiếu bản tùy chọn -------------------------------------------------------------------


@pytest.mark.parametrize("name", OPTIONAL)
@pytest.mark.parametrize("how", BROKEN)
def test_without_an_optional_input_the_view_stands_but_says_so(name, how):
    make, status = BROKEN[how]
    v = view(**{name: make(name)})
    assert v.usable and v.state == view().state
    assert (v.quality_flags, v.data_quality) == ((f"{name}:{status}",), 0.5)
    assert v.expires_at == EXPIRES  # hạn của bản không dùng không được tính


def test_flags_of_an_expired_optional_input_are_not_repeated():
    v = view(**{POS: row(POS, risk_flags=["OI_UP_PRICE_DOWN"], quality=0.5,
                         quality_flags=["HOURS_MISSING"], expires_at=(NOW - SEC).isoformat())})
    assert (v.risk_flags, v.quality_flags) == ((), ("POSITIONING:STALE",))


# --- 4-C03: hai bản nói về hai nến khác nhau -----------------------------------------------------


@pytest.mark.parametrize("name", [TEC, REG])
def test_technical_and_regime_must_be_about_the_same_candle(name):
    old = row(name, as_of=(T - H).isoformat())
    v = view(**{name: old})
    assert (v.usable, v.reasons) == (False, ("BARS_DIFFER",))
    # Đã có lý do thiếu thì không so nến nữa.
    assert view(**{name: old, EVT: None}).reasons == ("EVENT:MISSING",)
    # Các bản khác có mốc giờ riêng, không cần trùng.
    assert view(**{POS: row(POS, as_of=(T - H).isoformat())}).usable


# --- 4-C04: cờ rủi ro và chất lượng ---------------------------------------------------------------


def test_risk_flags_of_every_used_input_are_joined_once():
    v = view(**{TEC: row(TEC, risk_flags=["HIGH_VOLATILITY"]),
                REG: row(REG, risk_flags=["HIGH_VOLATILITY"]),
                EVT: row(EVT, risk_flags=["EVENT_WINDOW"]),
                POS: row(POS, risk_flags=["OI_UP_PRICE_DOWN"]),
                NWS: row(NWS, risk_flags=["FED_HOLD"])})
    assert v.risk_flags == ("HIGH_VOLATILITY", "EVENT_WINDOW", "OI_UP_PRICE_DOWN", "FED_HOLD")


def test_quality_is_the_worst_input_not_an_average():
    v = view(**{REG: row(REG, quality=0.5, quality_flags=["EXTREME_BAR"]),
                TEC: row(TEC, quality=0.4, quality_flags=["EXTREME_BAR", "ZERO_VOLUME"]),
                NWS: None})
    assert v.data_quality == 0.4
    assert view(**{POS: row(POS, quality=0.3)}).data_quality == 0.3  # bản tùy chọn cũng tính
    assert v.quality_flags == ("NEWS:MISSING", "TECHNICAL:EXTREME_BAR", "TECHNICAL:ZERO_VOLUME",
                               "REGIME:EXTREME_BAR")


# --- 4-C05: hết hạn ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", REQUIRED + OPTIONAL)
def test_expires_with_the_first_input_to_expire(name):
    soon = NOW + 5 * SEC
    v = view(**{name: row(name, expires_at=soon.isoformat())})
    assert v.expires_at == soon
    assert v.usable_at(soon - SEC / 1000) and not v.usable_at(soon)
    assert not v.usable_at(NOW - SEC)  # chưa có nhận định này lúc đó


# --- 4-C06: không nhìn trước, không lẫn cặp ------------------------------------------------------


@pytest.mark.parametrize("bad", [
    {"at": NOW + SEC}, {"res": result(TEC, at=NOW + SEC)},
    {"res": result(TEC, symbol=ETH)}, {"res": result(TEC, symbol=None)},
    {"res": result(REG)}, {"res": result(TEC, analyst=REG)},
    {"res": result(TEC, version="technical-1")}])
def test_result_from_the_future_or_of_something_else_is_a_bug_not_a_view(bad):
    with pytest.raises(ValueError, match="TECHNICAL"):
        view(**{TEC: row(TEC, **bad)})


def test_shared_result_must_not_name_a_pair():
    with pytest.raises(ValueError, match="EVENT"):
        view(**{EVT: row(EVT, result(EVT, symbol=None) | {"symbol": BTC})})


def test_known_exactly_now_counts():
    assert view(now=T + 31 * SEC).usable


# --- mã nhận định --------------------------------------------------------------------------------


def test_view_id_follows_inputs_and_their_state_not_the_clock():
    v = view()
    raw = f"{VERSION}|{BTC}|" + "|".join(f"{n}:j-{n}:HEALTHY" for n in REQUIRED + OPTIONAL)
    assert v.view_id == hashlib.sha256(raw.encode()).hexdigest()[:40]
    assert v.view_id == view(now=NOW + MIN).view_id
    others = {
        view(**{NWS: None}).view_id, view(**{NWS: row(NWS, status="STALE")}).view_id,
        view(**{NWS: row(NWS, job_id="khác")}).view_id, view(now=EXPIRES).view_id,
        build(rows(**{n: row(n, symbol=ETH) for n in (TEC, REG, POS)}), symbol=ETH,
              now=NOW).view_id}
    assert len(others) == 5 and v.view_id not in others


# --- contract ------------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [
    {"reasons": ("X",)}, {"usable": False}, {"state": None}, {"expires_at": None},
    {"data_quality": 0}, {"expires_at": NOW}, {"bias": "LONG"}])
def test_contract_refuses_a_half_usable_view(change):
    with pytest.raises(ValidationError):
        view().model_copy(update=change)


@pytest.mark.parametrize("change", [
    {"reasons": ()}, {"usable": True}, {"expires_at": EXPIRES}, {"data_quality": 0.5},
    {"risk_flags": ("X",)}, {"quality_flags": ("X",)},
    {"state": view().state}])
def test_contract_refuses_an_unusable_view_that_carries_something(change):
    with pytest.raises(ValidationError):
        view(**{TEC: None}).model_copy(update=change)


# --- đầu ra thật của năm bản phân tích -----------------------------------------------------------


def shifted(o, **over):
    """Cùng nội dung, dời về cùng một giờ (mỗi file test dùng một ngày khác nhau)."""
    return o.model_copy(update={"as_of": T, "computed_at": T + 30 * SEC, "expires_at": EXPIRES}
                        | over).model_dump(mode="json")


def test_reads_what_the_analysts_really_produce():
    PO, NW, EV = test_positioning_analyst, test_news_analyst, test_event
    tec = test_technical.run(test_technical.walk()).model_copy(update={"symbol": BTC})
    reg = test_regime.run(test_regime.walk())
    outs = {TEC: tec, REG: reg, EVT: EV.run([EV.ev(EV.E.GDP, EV.NOW + MIN)]),
            POS: PO.run(PO.world(oi=(100, 104), price=(50_000, 49_000))),
            NWS: NW.run([NW.post()], [])}
    v = view(**{n: row(n, shifted(o)) for n, o in outs.items()})
    assert v.usable and (v.state.h1_trend, v.state.higher_timeframes) == (
        tec.features["trend"], tec.features["alignment"])
    assert (v.state.regime, v.state.recent_direction, v.state.near_threshold) == tuple(
        reg.features[k] for k in ("regime", "direction", "near_threshold"))
    assert {"EVENT_WINDOW", "OI_UP_PRICE_DOWN", "FED_HOLD"} <= set(v.risk_flags)


def test_versions_are_the_running_ones():
    assert VERSIONS == {m.ANALYST: m.VERSION
                        for m in (technical, regime, event, positioning, news)}


# --- đọc từ nhật ký thật -------------------------------------------------------------------------


class Rig:
    def __init__(self, repo):
        self.jobs, self.n = JobLogStore(repo), 0

    def save(self, name, *, at=T + 31 * SEC, state=JobState.SUCCEEDED, version=None, **over):
        self.n += 1
        ok = state is JobState.SUCCEEDED
        assert self.jobs.write(JobRow(
            f"j{self.n}", f"e{self.n}", name, version or VERSIONS[name], state, 1, at,
            None if ok else "X", result(name, at=min(at, T + 30 * SEC), **over) if ok else None))
        return f"j{self.n}"

    def all(self, **over):
        return {n: self.save(n, **over) for n in REQUIRED + OPTIONAL}


@pytest.fixture
def x(pg_repo):
    return Rig(pg_repo)


def used(v):
    return {i.analyst: i.job_id for i in v.inputs}


def test_reads_the_latest_result_of_this_pair_and_this_version(x):
    ids = x.all()
    x.save(TEC, symbol=ETH)
    x.save(TEC, version="technical-1", expires_at=(T + 9 * H).isoformat())
    x.save(TEC, state=JobState.DEAD)
    v = view_at(x.jobs, BTC, NOW)
    assert v.usable and used(v) == ids
    new = x.save(TEC, at=T + 40 * SEC, risk_flags=["HIGH_VOLATILITY"])
    v = view_at(x.jobs, BTC, NOW)
    assert used(v) == ids | {TEC: new} and v.risk_flags == ("HIGH_VOLATILITY",)
    assert view_at(x.jobs, ETH, NOW).reasons == ("REGIME:MISSING",)


def test_never_falls_back_to_an_older_good_result(x):
    x.all()
    x.save(REG, at=T + 40 * SEC, status="INVALID")
    assert view_at(x.jobs, BTC, NOW).reasons == ("REGIME:INVALID",)


def test_asking_about_the_past_gives_the_view_of_the_past(x):
    """4-C07: thứ biết sau không đổi nhận định cũ."""
    assert view_at(x.jobs, BTC, NOW).reasons == (
        "TECHNICAL:MISSING", "REGIME:MISSING", "EVENT:MISSING")
    x.all()
    before = view_at(x.jobs, BTC, NOW)
    x.save(TEC, at=NOW + SEC, status="STALE")
    x.save(NWS, at=NOW + timedelta(microseconds=1), risk_flags=["FED_HOLD"])
    assert view_at(x.jobs, BTC, NOW) == before and before.usable
    assert view_at(x.jobs, BTC, NOW + SEC).reasons == ("TECHNICAL:STALE",)
    assert view_at(x.jobs, BTC, T + 30 * SEC).reasons[0] == "TECHNICAL:MISSING"


def test_results_older_than_a_day_count_as_none(x):
    x.all(expires_at=(T + 99 * H).isoformat())
    edge = T + 31 * SEC + 24 * H
    assert view_at(x.jobs, BTC, edge - SEC).usable
    assert view_at(x.jobs, BTC, edge).reasons[0] == "TECHNICAL:MISSING"


def test_api_gives_every_pair_at_one_moment(x):
    app = FastAPI()
    app.include_router(router(x.jobs, lambda: NOW))
    ids = x.all()
    x.save(TEC, symbol=ETH)
    r = TestClient(app).get("/api/market-views")
    assert r.status_code == 200
    btc, eth = r.json()
    assert btc == view_at(x.jobs, BTC, NOW).model_dump(mode="json")
    assert (btc["symbol"], btc["usable"], btc["inputs"][0]["job_id"]) == (BTC, True, ids[TEC])
    assert (eth["symbol"], eth["usable"], eth["reasons"]) == (ETH, False, ["REGIME:MISSING"])
    assert btc["computed_at"] == eth["computed_at"]


def test_running_app_needs_login(pg_repo):
    cfg = load_auth_config({PASSWORD_HASH_VAR: HASH, PUBLIC_URL_VAR: URL})
    app = create_app(pg_repo, cfg, binance_env=BinanceEnv.TESTNET, disk_paths=())
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        assert c.get("/api/market-views").status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        assert [(v["symbol"], v["usable"]) for v in c.get("/api/market-views").json()] == [
            (BTC, False), (ETH, False)]


def test_random_histories_match_a_second_way_of_working_it_out(x):
    """Viết lại luật theo cách khác (quét cả danh sách bằng Python) rồi so ở nhiều thời điểm."""
    rng, log = random.Random(4), []
    names, states = REQUIRED + OPTIONAL, ["HEALTHY"] * 6 + ["STALE", "MISSING", "INVALID"]
    for i in range(160):
        name, sym = rng.choice(names), rng.choice([BTC, BTC, ETH])
        at = T + i * 25 * SEC
        over = {"symbol": sym, "status": rng.choice(states), "quality": rng.choice([1.0, 0.5]),
                "as_of": (T + rng.choice([0, 0, 0, 1]) * MIN if at > T + MIN else T).isoformat(),
                "expires_at": (at + rng.randint(1, 60) * MIN).isoformat(),
                "risk_flags": rng.sample(["A", "B", "C"], rng.randint(0, 2))}
        res = result(name, at=at, **over)
        jid = f"r{i}"
        assert x.jobs.write(JobRow(jid, jid, name, VERSIONS[name], JobState.SUCCEEDED, 1, at, None,
                                   res))
        log.append((at, jid, res))
    usable = 0
    for k in range(120):
        now = T + k * 37 * SEC
        for sym in (BTC, ETH):
            last = {}
            for at, jid, res in log:
                if at <= now and res["symbol"] in (sym, None):
                    last[res["analyst"]] = (jid, res)
            alive = {n: r for n, (_, r) in last.items() if r["status"] == "HEALTHY"
                     and now < datetime.fromisoformat(r["expires_at"])}
            ok = {TEC, REG, EVT} <= set(alive) and alive[TEC]["as_of"] == alive[REG]["as_of"]
            v = view_at(x.jobs, sym, now)
            assert v.usable == ok and used(v) == {n: last.get(n, (None,))[0] for n in names}
            if ok:
                usable += 1
                assert v.expires_at == min(datetime.fromisoformat(r["expires_at"])
                                           for r in alive.values())
                assert set(v.risk_flags) == {f for r in alive.values() for f in r["risk_flags"]}
                worst = min(r["data_quality"] for r in alive.values())
                assert v.data_quality == (worst if len(alive) == 5 else min(worst, 0.5))
    assert 20 < usable < 220  # thật sự có cả hai loại


def test_version_changes_when_the_rules_change():
    """Số tham chiếu: đỏ thì tăng ``VERSION`` rồi mới sửa số này."""
    assert VERSION == "market-view-1"
    v = view(**{NWS: None, TEC: row(TEC, quality=0.5, quality_flags=["EXTREME_BAR"],
                                    risk_flags=["HIGH_VOLATILITY"])})
    assert v.model_dump(mode="json", exclude={"inputs", "view_id"}) == {
        "version": "market-view-1", "symbol": BTC, "computed_at": "2026-12-22T09:01:10Z",
        "expires_at": "2026-12-22T10:02:00Z", "usable": True, "reasons": [], "data_quality": 0.5,
        "state": {"bar_close": "2026-12-22T09:00:00Z", "regime": "TREND", "recent_direction": "UP",
                  "near_threshold": False, "h1_trend": "UP", "higher_timeframes": "PARTIAL"},
        "risk_flags": ["HIGH_VOLATILITY"],
        "quality_flags": ["NEWS:MISSING", "TECHNICAL:EXTREME_BAR"]}


def test_status_at_matches_usable_at():
    o = test_regime.run(test_regime.walk())
    assert o.status_at(o.computed_at) is SourceStatus.HEALTHY
    assert o.status_at(o.expires_at) is SourceStatus.STALE
    assert o.status_at(o.computed_at - SEC) is SourceStatus.STALE
