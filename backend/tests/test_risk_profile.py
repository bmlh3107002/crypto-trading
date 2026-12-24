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

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import Side
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.risk import policy
from crypto_trading.storage.repository import StaleStateError
from crypto_trading.storage.risk_ledger import LedgerRefusal, RiskLedger
from crypto_trading.storage.risk_profile import RiskProfileStore
from crypto_trading.storage.schema import risk_profiles
from tests.conftest import T0
from tests.test_auth import HASH, PASSWORD, URL, Clock

GOOD = {"paper_capital": "1000", "risk_percent": "2", "max_leverage": 30, "daily_loss_percent": "5",
        "weekly_loss_percent": "10"}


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
    {"risk_percent": "0"}, {"risk_percent": "-1"}, {"risk_percent": "100.01"},
    {"risk_percent": "1.234"}, {"risk_percent": "NaN"},
    {"daily_loss_percent": "0"}, {"daily_loss_percent": "100.01"}, {"daily_loss_percent": None},
    {"weekly_loss_percent": "-1"}, {"weekly_loss_percent": "101"},
    {"max_leverage": 0}, {"max_leverage": 126}, {"max_leverage": -5}, {"max_leverage": 10.5},
    {"max_leverage": "10"}, {"max_leverage": True}, {"leverage": 5},
])
def test_settings_outside_the_limits_are_rejected(over):  # 5-C13
    with pytest.raises(ValidationError):
        settings(**over)


def test_limits_are_inclusive_and_budget_by_hand():
    s = settings(paper_capital="10000000", risk_percent="100", max_leverage=125,
                 daily_loss_percent="100", weekly_loss_percent="100")
    assert (s.risk_budget, s.open_risk_percent) == (10_000_000, 100)
    assert settings(paper_capital="100", risk_percent="15").risk_budget == 15
    assert settings(paper_capital="150.50", risk_percent="1.5").risk_budget == D("2.2575")
    assert settings(risk_percent="0.01").risk_budget == D("0.1")


HUGE = {"risk_percent": "100", "max_leverage": 125, "daily_loss_percent": "100",
        "weekly_loss_percent": "100"}


def five(p) -> tuple:
    return (p.risk_percent, p.open_risk_percent, p.daily_loss_percent, p.weekly_loss_percent,
            p.max_leverage)


def test_the_users_numbers_never_loosen_the_bots_own_rules():  # CL-C75, DEC-87
    assert five(profile(**HUGE).capped()) == (2, 2, 5, 10, 30)
    # Số chặt hơn luật thì giữ; mỗi số kẹp riêng.
    tight = {"risk_percent": "0.5", "max_leverage": 3, "daily_loss_percent": "1",
             "weekly_loss_percent": "4"}
    assert five(profile(**tight).capped()) == (D("0.5"), 2, 1, 4, 3)
    for k, v in HUGE.items():
        assert five(profile(**{k: v}).capped()) == (2, 2, 5, 10, 30)
    p = profile(**HUGE)
    assert (p.capped().version, p.capped().paper_capital) == (p.version, p.paper_capital)
    assert p.capped().capped() == p.capped()


def test_the_bots_ledger_only_sees_the_capped_numbers(sqlite_file_repo):  # CL-C75
    store = RiskProfileStore(sqlite_file_repo)
    store.save(settings(**HUGE), after=0, at=T0, actor="user")
    ledger = RiskLedger(sqlite_file_repo, clock=lambda: T0 + timedelta(hours=1))
    b = ledger.budget()
    assert (b.per_trade, b.open_left, b.day.limit, b.week.limit) == (20, 20, 50, 100)
    assert ledger.reserve("a" * 40, "BTCUSDT", Side.LONG, D("20.01")) is LedgerRefusal.OVER_BUDGET
    assert store.history()[0].risk_percent == 100  # số người dùng nhập vẫn còn nguyên


# --- lưu trữ --------------------------------------------------------------------------------------


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def repo(request):
    return request.getfixturevalue(request.param)


def test_versions_are_kept_newest_first(repo):
    store = RiskProfileStore(repo)
    assert store.history() == []
    a = store.save(settings(), after=0, at=T0, actor="user")
    b = store.save(settings(paper_capital="1234.56", risk_percent="100", max_leverage=125,
                            daily_loss_percent="30.25", weekly_loss_percent="100"), after=1,
                   at=T0 + timedelta(hours=1), actor="user")
    assert (a.version, b.version) == (1, 2)
    assert store.history() == [b, a] and store.history(limit=1) == [b]
    assert (b.paper_capital, *five(b)) == (D("1234.56"), 100, 100, D("30.25"), 100, 125)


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
                                  {"max_leverage": 0}, {"daily_loss_percent": 0},
                                  {"weekly_loss_percent": -1}, {"daily_loss_percent": None}])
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
    assert client.get("/api/risk").json() == {"profile": None}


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
    v = saved(client, 1, risk_percent="15", max_leverage=50, daily_loss_percent="30",
              weekly_loss_percent="70").json()
    p = v["profile"]
    assert (p["version"], p["actor"], p["max_leverage"]) == (2, "user", 50)
    assert (p["risk_percent"], p["daily_loss_percent"], p["weekly_loss_percent"]) == (
        "15.00", "30.00", "70.00")
    assert RiskProfile.model_validate(p).at == clock.t
    a = repo.audit()[0]
    assert (a.action, a.outcome, a.actor) == ("risk.save", "ACCEPTED", "user")
    assert a.payload == {"paper_capital": "1000", "risk_percent": "15", "max_leverage": 50,
                         "daily_loss_percent": "30", "weekly_loss_percent": "70", "version": 2}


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
    GOOD | {"after": 0, "costs": {}}, GOOD | {"after": 0, "max_leverage": 126},
    GOOD | {"after": 0, "risk_percent": "100.5"},
    {k: v for k, v in GOOD.items() if k != "weekly_loss_percent"} | {"after": 0},
    GOOD | {"after": 0, "reauthenticated": True},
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
