"""GĐ5 bước 2 — RPF-01, RPF-02 (case 5-C13 … 5-C19): hồ sơ rủi ro có phiên bản và API của nó."""

from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from crypto_trading.api import risk as risk_api
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.risk_ledger import LedgerEvent
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.contracts.strategy import StrategyResult
from crypto_trading.risk import policy
from crypto_trading.risk.budget import budget
from crypto_trading.risk.sizing import Refusal
from crypto_trading.storage.repository import StaleStateError
from crypto_trading.storage.risk_profile import RiskProfileStore
from crypto_trading.storage.schema import risk_profiles
from tests.conftest import T0
from tests.test_auth import HASH, PASSWORD, URL, Clock
from tests.test_market_facts import rules as real_rules
from tests.test_market_view import NOW

GOOD = {"paper_capital": "1000", "risk_percent": "2", "max_leverage": 30}


def settings(**over) -> RiskSettings:
    return RiskSettings(**GOOD | over)


def profile(**over) -> RiskProfile:
    return RiskProfile(**GOOD | over, version=1, at=T0, actor="user")


# --- giới hạn -------------------------------------------------------------------------------------


def test_policy_is_what_the_user_approved():
    c = policy.COSTS
    assert (c.taker_fee, c.entry_slippage, c.stop_slippage, c.funding) == (
        D("0.0005"), D("0.0002"), D("0.001"), D("0.001"))
    assert (policy.MAX_RISK_PERCENT, policy.MAX_OPEN_RISK_PERCENT, policy.DAILY_LOSS_PERCENT,
            policy.WEEKLY_LOSS_PERCENT, policy.MAX_LEVERAGE) == (2, 2, 5, 10, 30)


@pytest.mark.parametrize("over", [
    {"paper_capital": "0"}, {"paper_capital": "-1"}, {"paper_capital": "10000000.01"},
    {"paper_capital": "100.001"}, {"paper_capital": "NaN"}, {"paper_capital": "Infinity"},
    {"paper_capital": None}, {"paper_capital": "1.000,5"},
    {"risk_percent": "0"}, {"risk_percent": "-1"}, {"risk_percent": "2.01"},
    {"risk_percent": "1.234"}, {"risk_percent": "NaN"},
    {"max_leverage": 0}, {"max_leverage": 31}, {"max_leverage": -5}, {"max_leverage": 10.5},
    {"max_leverage": "10"}, {"max_leverage": True}, {"leverage": 5},
])
def test_settings_outside_the_limits_are_rejected(over):  # 5-C13
    with pytest.raises(ValidationError):
        settings(**over)


def test_limits_are_inclusive_and_budget_by_hand():
    s = settings(paper_capital="10000000", risk_percent="2", max_leverage=1)
    assert s.risk_budget == 200_000
    assert settings(paper_capital="150.50", risk_percent="1.5").risk_budget == D("2.2575")
    assert settings(risk_percent="0.01").risk_budget == D("0.1")


# --- lưu trữ --------------------------------------------------------------------------------------


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def repo(request):
    return request.getfixturevalue(request.param)


def test_versions_are_kept_newest_first(repo):
    store = RiskProfileStore(repo)
    assert store.history() == []
    a = store.save(settings(), after=0, at=T0, actor="user")
    b = store.save(settings(paper_capital="1234.56", risk_percent="1.25", max_leverage=7), after=1,
                   at=T0 + timedelta(hours=1), actor="user")
    assert (a.version, b.version) == (1, 2)
    assert store.history() == [b, a] and store.history(limit=1) == [b]
    assert (b.paper_capital, b.risk_percent, b.max_leverage) == (D("1234.56"), D("1.25"), 7)


@pytest.mark.parametrize("after", [0, 2, 5])
def test_only_the_next_version_can_be_written(repo, after):  # 5-C14
    store = RiskProfileStore(repo)
    store.save(settings(), after=0, at=T0, actor="user")
    with pytest.raises(StaleStateError):
        store.save(settings(max_leverage=5), after=after, at=T0, actor="user")
    assert [p.version for p in store.history()] == [1]


def test_two_saves_at_once_keep_exactly_one(pg_repo):  # 5-C14
    store, gate, got = RiskProfileStore(pg_repo), threading.Barrier(8), []

    def go(i):
        gate.wait()
        try:
            got.append(store.save(settings(max_leverage=i + 1), after=0, at=T0, actor="user"))
        except StaleStateError:
            got.append(None)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    won = [p for p in got if p]
    assert len(got) == 8 and len(won) == 1 and store.history() == won


@pytest.mark.parametrize("over", [{"version": 0}, {"paper_capital": 0}, {"risk_percent": 0},
                                  {"max_leverage": 0}])
def test_database_refuses_nonsense_too(pg_repo, over):
    row = {"version": 1, "at": T0, "actor": "user"} | GOOD | over
    with pytest.raises(IntegrityError), pg_repo.engine.begin() as conn:
        conn.execute(insert(risk_profiles).values(**row))


# --- API ------------------------------------------------------------------------------------------


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def client(repo, clock):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    with TestClient(create_app(repo, cfg, clock=clock, binance_env="TESTNET"), base_url=URL,
                    headers={"Origin": URL}) as c:
        assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
        yield c


def reauth(c):
    assert c.post("/api/auth/reauth", json={"password": PASSWORD}).status_code == 200


def save(c, after=0, **over):
    return c.post("/api/risk", json=GOOD | {"after": after} | over)


def saved(c, after=0, **over):
    reauth(c)
    return save(c, after, **over)


def test_requires_login(repo, clock):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    with TestClient(create_app(repo, cfg, clock=clock, binance_env="TESTNET"), base_url=URL,
                    headers={"Origin": URL}) as c:
        assert c.get("/api/risk").status_code == 401 and save(c).status_code == 401


def test_without_a_profile_nothing_is_made_up(client):  # 5-C15
    v = client.get("/api/risk").json()
    assert (v["profile"], v["history"], v["examples"]) == (None, [], [])
    assert v["limits"] == {
        "policy_version": "risk-policy-4", "max_leverage": 30, "max_risk_percent": "2",
        "max_open_risk_percent": "2", "daily_loss_percent": "5", "weekly_loss_percent": "10",
        "liquidation_buffer": "1.5", "costs": {
            "taker_fee": "0.0005", "entry_slippage": "0.0002", "stop_slippage": "0.001",
            "funding": "0.001"}}


def test_every_save_needs_the_password_again(client, repo, clock):  # 5-C16
    assert save(client).status_code == 403
    r = saved(client)
    assert r.status_code == 200 and r.json()["profile"]["version"] == 1
    assert save(client, 1, paper_capital="2000").status_code == 403  # lần nhập lại đã dùng
    reauth(client)
    clock.t += timedelta(minutes=6)
    assert save(client, 1, paper_capital="2000").status_code == 403  # quá hạn 5 phút
    assert [p.version for p in RiskProfileStore(repo).history()] == [1]
    assert [(a.outcome, a.payload.get("reason")) for a in repo.audit()] == [
        ("REJECTED", "REAUTH_REQUIRED"), ("REJECTED", "REAUTH_REQUIRED"), ("ACCEPTED", None),
        ("REJECTED", "REAUTH_REQUIRED")]


def test_save_records_who_when_and_what(client, repo, clock):
    saved(client)
    clock.t += timedelta(minutes=10)
    v = saved(client, 1, risk_percent="1.5", max_leverage=10).json()
    p = v["profile"]
    assert (p["version"], p["actor"], p["risk_percent"], p["max_leverage"]) == (2, "user", "1.50",
                                                                                10)
    assert RiskProfile.model_validate(p).at == clock.t
    assert [x["version"] for x in v["history"]] == [2, 1]
    a = repo.audit()[0]
    assert (a.action, a.outcome, a.actor) == ("risk.save", "ACCEPTED", "user")
    assert a.payload == {"paper_capital": "1000", "risk_percent": "1.5", "max_leverage": 10,
                         "version": 2}


def test_unchanged_save_adds_no_version(client, repo):
    saved(client)
    assert saved(client, 1, paper_capital="1000.00").json()["profile"]["version"] == 1
    assert repo.audit()[0].outcome == "NOOP"


def test_save_from_an_old_screen_is_refused(client, repo):  # 5-C14
    saved(client)
    saved(client, 1, max_leverage=10)
    assert saved(client, 1, max_leverage=20).status_code == 409
    assert saved(client, 1).status_code == 409  # trùng bản 1 nhưng bản 1 không còn là bản cuối
    assert saved(client, 1, max_leverage=10).status_code == 409  # đúng số mới, màn hình vẫn cũ
    assert client.get("/api/risk").json()["profile"]["max_leverage"] == 10
    assert repo.audit()[0].payload == {"reason": "STALE_VERSION", "after": 1}


@pytest.mark.parametrize("body", [
    {}, GOOD, GOOD | {"after": -1}, GOOD | {"after": True}, GOOD | {"after": 0, "version": 9},
    GOOD | {"after": 0, "costs": {}}, GOOD | {"after": 0, "max_leverage": 31},
    GOOD | {"after": 0, "risk_percent": "2.5"}, GOOD | {"after": 0, "reauthenticated": True},
])
def test_bad_body_is_rejected(client, repo, body):  # 5-C13
    reauth(client)
    assert client.post("/api/risk", json=body).status_code == 422
    assert RiskProfileStore(repo).history() == []


def test_bad_origin_is_rejected(client, repo):
    reauth(client)
    r = client.post("/api/risk", json=GOOD | {"after": 0}, headers={"Origin": "https://evil.test"})
    assert r.status_code == 403 and RiskProfileStore(repo).history() == []


def test_lost_audit_does_not_claim_the_save_failed(client, repo, monkeypatch):  # 5-C17
    reauth(client)

    def boom(*_):
        raise OSError

    monkeypatch.setattr(repo, "append_audit", boom)
    assert save(client).json()["profile"]["version"] == 1


# --- ví dụ ----------------------------------------------------------------------------------------


class Jobs:
    def __init__(self, **by_symbol):
        self.rows = by_symbol

    def last_result(self, job_type, version, symbol):
        assert (job_type, version) == ("STRATEGY", "breakout-1")
        return self.rows.get(symbol)


class Rules:
    def __init__(self, **by_symbol):
        self.rows = by_symbol

    def last(self, env, symbol):
        assert env is BinanceEnv.MAINNET
        return (self.rows[symbol], T0) if symbol in self.rows else None


H4_BAR = StrategyResult(
    strategy="breakout-1", symbol="BTCUSDT", timeframe="4h", as_of=NOW - timedelta(minutes=5),
    computed_at=NOW - timedelta(minutes=4), expires_at=NOW + timedelta(hours=4), status="HEALTHY",
    close=D(40000), atr=D(200), channel_high=D(41000), channel_low=D(39000),
).model_dump(mode="json")


def example(side=Side.LONG, *, rules=None, now=NOW, **over):
    rules = {"BTCUSDT": real_rules()} if rules is None else rules
    p = profile(**over)
    return risk_api.example(p, budget([p], [], now), "BTCUSDT", side, Jobs(BTCUSDT=H4_BAR),
                            Rules(**rules), now)


def test_example_by_hand():
    # Mua 40.000, SL 2 × 200 → 39.600. Vào xấu nhất 40.008, ra xấu nhất 39.560,4. Lỗ 1 BTC =
    # giá 447,6 + phí 0,0005 × 79.568,4 = 39,7842 + funding 0,001 × 40.008 = 40,008 → 527,3922.
    # Được lỗ 20 → 0,037 BTC, lỗ 19,5135114.
    e = example()
    assert (e.missing, e.refused) == (None, None)
    assert (e.order.stop, e.order.qty, e.order.loss_at_stop, e.order.leverage) == (
        39600, D("0.037"), D("19.5135114"), 30)
    s = example(Side.SHORT)
    assert (s.side, s.order.stop, s.order.side) == (Side.SHORT, 40400, Side.SHORT)
    assert example(max_leverage=5).order.leverage == 5


def test_example_uses_the_money_left_not_the_money_typed():
    # Vốn nhập 1.000, đã lỗ 500 → được lỗ 10 → 0,018 BTC (10 ÷ 527,3922 = 0,01896).
    row = dict(trade_id="0" * 40, at=T0, symbol="BTCUSDT", side="LONG", risk=D(20))
    p = profile()
    b = budget([p], [LedgerEvent(**row, kind="RESERVE", profile_version=1),
                     LedgerEvent(**row, kind="CLOSE", pnl=D(-500))], NOW)
    e = risk_api.example(p, b, "BTCUSDT", Side.LONG, Jobs(BTCUSDT=H4_BAR),
                         Rules(BTCUSDT=real_rules()), NOW)
    assert e.order.qty == D("0.018")


def test_example_says_when_the_capital_is_too_small():  # 5-C18
    e = example(paper_capital="10")
    assert e.order is None and e.refused.reason is Refusal.BUDGET_TOO_SMALL
    assert e.refused.need == D("1.0547844")  # 0,002 BTC × 527,3922


def test_example_without_fresh_data_shows_no_numbers():  # 5-C19
    p = profile()
    none = risk_api.example(p, budget([p], [], NOW), "BTCUSDT", Side.LONG, Jobs(),
                            Rules(BTCUSDT=real_rules()), NOW)
    old = example(now=NOW + timedelta(days=1))
    bare = example(rules={})
    assert (none.missing, old.missing, bare.missing) == ("NO_ANALYSIS", "NO_ANALYSIS", "NO_RULES")
    assert all(e.order is None and e.refused is None for e in (none, old, bare))


def test_view_has_an_example_for_each_symbol_and_side(client):
    v = saved(client).json()
    assert v["example_stop_atr"] == 2
    assert [(e["symbol"], e["side"], e["missing"]) for e in v["examples"]] == [
        (s, side, "NO_ANALYSIS") for s in ("BTCUSDT", "ETHUSDT") for side in ("LONG", "SHORT")]
