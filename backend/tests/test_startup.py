"""DB-03: quy tắc khôi phục khi khởi động (case 0-C01, 0-C02)."""

from __future__ import annotations

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from crypto_trading.common.enums import SafetyState, TradingMode
from crypto_trading.storage.schema import mode_changes, safety_transitions
from crypto_trading.storage.startup import (
    STARTUP_RELOCK,
    STARTUP_REVIEW,
    StartupError,
    apply_startup,
    restore_mode,
)
from tests.conftest import T0
from tests.test_records import mc, st

REPOS = ["sqlite_file_repo", "pg_repo"]


@pytest.fixture(params=REPOS)
def repo(request):
    return request.getfixturevalue(request.param)


def clock():
    return T0


def chain(repo, *states):
    """Ghi xích Safety PAUSED → states[0] → states[1] ..."""
    prev, cur = None, "PAUSED"
    for s in states:
        t = st(prev_transition_id=prev, from_state=cur, to_state=s)
        repo.append_safety(t)
        prev, cur = t.transition_id, s


def test_fresh_db_starts_paused_paper_and_writes_nothing(repo):
    r = apply_startup(repo, clock)
    assert (r.safety, r.mode) == (SafetyState.PAUSED, TradingMode.PAPER)
    assert repo.safety_history() == [] and repo.audit() == []


def test_active_downgraded_to_paused_with_event(repo):
    # 0-C01
    chain(repo, "ACTIVE")
    r = apply_startup(repo, clock)
    assert r.safety is SafetyState.PAUSED
    last = repo.last_safety()
    assert (last.from_state, last.to_state) == ("ACTIVE", "PAUSED")
    assert last.reason_code == STARTUP_REVIEW
    assert (last.actor, last.trigger_source) == ("system", "startup")


@pytest.mark.parametrize("final", ["PAUSED", "HALTED"])
def test_paused_and_halted_kept(repo, final):
    chain(repo, "ACTIVE", final) if final == "HALTED" else chain(repo, "ACTIVE", "PAUSED")
    n = len(repo.safety_history())
    r = apply_startup(repo, clock)
    assert r.safety == final
    assert len(repo.safety_history()) == n


def test_halted_never_auto_cleared_across_many_restarts(repo):
    chain(repo, "HALTED")
    for _ in range(3):
        assert apply_startup(repo, clock).safety is SafetyState.HALTED
    assert len(repo.safety_history()) == 1


def test_restart_twice_is_idempotent(repo):
    chain(repo, "ACTIVE")
    apply_startup(repo, clock)
    apply_startup(repo, clock)
    assert [t.to_state for t in repo.safety_history()] == ["ACTIVE", "PAUSED"]


@pytest.mark.parametrize("last", ["LIVE", "SHADOW", "BACKTEST"])
def test_mode_relocked_to_paper_with_event_and_audit(repo, last):
    # 0-C02 (+ SHADOW, BACKTEST cũng về PAPER)
    prev = None
    for f, t in [("PAPER", last)] if last != "LIVE" else [("PAPER", "SHADOW"), ("SHADOW", "LIVE")]:
        c = mc(prev_change_id=prev, from_mode=f, to_mode=t)
        repo.append_mode(c)
        prev = c.change_id
    r = apply_startup(repo, clock)
    assert r.mode is TradingMode.PAPER
    last_change = repo.last_mode_change()
    assert (last_change.from_mode, last_change.to_mode) == (last, "PAPER")
    assert last_change.reason_code == STARTUP_RELOCK
    a = repo.audit()[0]
    assert a.action == "mode.startup" and a.payload["from"] == last and a.payload["recorded"]
    # Khởi động lần nữa: đã ở PAPER → không ghi thêm.
    apply_startup(repo, clock)
    assert len(repo.audit()) == 1


def test_mode_paper_kept_without_writes(repo):
    a = mc(from_mode="PAPER", to_mode="SHADOW")
    repo.append_mode(a)
    repo.append_mode(mc(prev_change_id=a.change_id, from_mode="SHADOW", to_mode="PAPER"))
    apply_startup(repo, clock)
    assert repo.audit() == []


@pytest.mark.parametrize("raw,relocked", [
    (None, None), ("PAPER", None), ("LIVE", "LIVE"), ("SHADOW", "SHADOW"),
    ("live", "live"), (" LIVE", " LIVE"), ("???", "???"),
])
def test_restore_mode_always_paper(raw, relocked):
    r = restore_mode(raw)
    assert r.mode is TradingMode.PAPER and r.relocked_from == relocked


def test_unreadable_mode_row_still_goes_paper_with_audit(repo):
    # DB nhận dòng (giá trị enum đúng) nhưng trường khác sai định dạng contract → không dựng được
    # sự kiện nối tiếp; vẫn phải về PAPER và ghi audit (recorded=False), không làm backend chết.
    with repo.engine.begin() as conn:
        conn.execute(insert(mode_changes).values(
            change_id="mc_" + "a" * 32, prev_change_id=None, from_mode="PAPER", to_mode="LIVE",
            reason_code="bad code", actor="user", at=T0))
    r = apply_startup(repo, clock)
    assert r.mode is TradingMode.PAPER
    a = repo.audit()[0]
    assert a.payload == {"from": "LIVE", "to": "PAPER", "recorded": False}


@pytest.mark.parametrize("table,values", [
    (mode_changes, dict(change_id="mc_" + "a" * 32, prev_change_id=None, from_mode="PAPER",
                        to_mode="TURBO", reason_code="X_X", actor="user", at=T0)),
    (safety_transitions, dict(transition_id="st_" + "b" * 32, prev_transition_id=None,
                              from_state="PAUSED", to_state="RUNNING", reason_code="X_X",
                              trigger_source="x", actor="user", at=T0, policy_version="p")),
])
def test_db_rejects_unknown_enum_values(repo, table, values):
    with pytest.raises(IntegrityError):
        with repo.engine.begin() as conn:
            conn.execute(insert(table).values(**values))


def test_unreadable_safety_history_refuses_startup(repo):
    # Không đọc được trạng thái Safety (có thể đang HALTED) → không được khởi động.
    with repo.engine.begin() as conn:
        conn.execute(insert(safety_transitions).values(
            transition_id="st_" + "b" * 32, prev_transition_id=None, from_state="PAUSED",
            to_state="HALTED", reason_code="bad code", trigger_source="x", actor="user", at=T0,
            policy_version="p"))
    with pytest.raises(StartupError):
        apply_startup(repo, clock)
