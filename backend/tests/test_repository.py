"""DB-03: repository — chạy trên cả SQLite và TimescaleDB thật (nếu có ``CT_TEST_DATABASE_URL``)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from crypto_trading.common.ids import new_id
from crypto_trading.contracts.records import AuditEntry, LoginEvent
from crypto_trading.storage.repository import StaleStateError
from tests.conftest import T0
from tests.test_records import mc, st

REPOS = ["sqlite_file_repo", "pg_repo"]


@pytest.fixture(params=REPOS)
def repo(request):
    return request.getfixturevalue(request.param)


def test_healthy(repo):
    assert repo.healthy()


def test_empty(repo):
    assert repo.safety_history() == [] and repo.last_safety() is None
    assert repo.last_mode_change() is None and repo.last_mode_raw() is None
    assert repo.audit() == [] and repo.login_events() == []


def test_safety_chain_roundtrip(repo):
    a = st(from_state="PAUSED", to_state="ACTIVE")
    repo.append_safety(a)
    b = st(prev_transition_id=a.transition_id, from_state="ACTIVE", to_state="HALTED",
           reason_code="KILL_SWITCH", at=T0 + timedelta(minutes=1))
    repo.append_safety(b)
    assert repo.safety_history() == [a, b]
    assert repo.last_safety() == b
    assert repo.last_safety().at.tzinfo is not None


def test_safety_first_event_must_start_from_paused_without_prev(repo):
    with pytest.raises(StaleStateError):
        repo.append_safety(st(from_state="ACTIVE", to_state="HALTED"))
    with pytest.raises(StaleStateError):
        repo.append_safety(st(prev_transition_id=new_id("st")))
    assert repo.safety_history() == []


def test_safety_stale_prev_rejected(repo):
    a = st()
    repo.append_safety(a)
    b = st(prev_transition_id=a.transition_id, from_state="ACTIVE", to_state="PAUSED")
    repo.append_safety(b)
    # Tiến trình khác vẫn tưởng sự kiện cuối là a → không được ghi đè.
    with pytest.raises(StaleStateError):
        repo.append_safety(st(prev_transition_id=a.transition_id, from_state="ACTIVE",
                              to_state="HALTED"))
    assert repo.safety_history() == [a, b]


def test_safety_from_state_must_match_current(repo):
    a = st()
    repo.append_safety(a)
    with pytest.raises(StaleStateError):
        repo.append_safety(st(prev_transition_id=a.transition_id, from_state="PAUSED",
                              to_state="HALTED"))


def test_safety_duplicate_id_rejected(repo):
    a = st()
    repo.append_safety(a)
    with pytest.raises(StaleStateError):
        repo.append_safety(a)


def test_mode_chain(repo):
    a = mc(from_mode="PAPER", to_mode="SHADOW")
    repo.append_mode(a)
    with pytest.raises(StaleStateError):
        repo.append_mode(mc(from_mode="PAPER", to_mode="LIVE"))  # prev sai
    with pytest.raises(StaleStateError):
        repo.append_mode(mc(prev_change_id=a.change_id, from_mode="PAPER", to_mode="LIVE"))
    b = mc(prev_change_id=a.change_id, from_mode="SHADOW", to_mode="LIVE")
    repo.append_mode(b)
    assert repo.last_mode_change() == b and repo.last_mode_raw() == "LIVE"


def test_audit_roundtrip_payload_json(repo):
    e = AuditEntry(at=T0, actor="system", action="mode.startup", outcome="ACCEPTED",
                   payload={"from": "LIVE", "n": 1, "at": T0, "px": Decimal("104321.5")},
                   detail="x")
    repo.append_audit(e)
    got = repo.audit()[0]
    assert got.payload == {"from": "LIVE", "n": 1, "at": "2026-12-15T01:00:00Z",
                           "px": "104321.5"}
    assert got.at == T0


def test_audit_newest_first(repo):
    for i in range(3):
        repo.append_audit(AuditEntry(at=T0 + timedelta(seconds=i), actor="system",
                                     action=f"a.n{i}", outcome="NOOP"))
    assert [a.action for a in repo.audit(limit=2)] == ["a.n2", "a.n1"]


def test_login_roundtrip_utc(repo):
    hcm = timezone(timedelta(hours=7))
    repo.append_login(LoginEvent(at=datetime(2026, 12, 15, 8, tzinfo=hcm), outcome="FAILURE",
                                 client="100.64.0.7", reason_code="BAD_PASSWORD"))
    got = repo.login_events()[0]
    assert got.at == T0 and got.at.utcoffset() == timedelta(0)
    assert got.at.astimezone(UTC) == T0
