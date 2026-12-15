"""SAF-01: Safety Supervisor — DB là nguồn sự thật, ghi trước khi đổi."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from crypto_trading.common.enums import SafetyState
from crypto_trading.safety.supervisor import SafetySupervisor, SafetyTransitionError
from crypto_trading.storage.repository import SqlRepository, StaleStateError
from crypto_trading.storage.startup import apply_startup
from tests.conftest import T0

REPOS = ["sqlite_file_repo", "pg_repo"]


@pytest.fixture(params=REPOS)
def repo(request):
    return request.getfixturevalue(request.param)


def sup(repo) -> SafetySupervisor:
    return SafetySupervisor(repo, "safety-1", clock=lambda: T0)


KW = dict(trigger_source="dashboard", actor="user")


def test_starts_paused_blocks_orders(repo):
    s = sup(repo)
    assert s.state is SafetyState.PAUSED and not s.allows_new_orders()
    assert s.allows_protective_actions()


def test_resume_pause_halt_cycle(repo):
    s = sup(repo)
    e = s.resume("USER_RESUME", **KW)
    assert e.from_state == "PAUSED" and e.to_state == "ACTIVE" and e.prev_transition_id is None
    assert s.allows_new_orders()
    s.pause("SPREAD_WIDE", trigger_source="fast-lane", actor="system")
    assert not s.allows_new_orders()
    s.resume("USER_RESUME", **KW)
    h = s.halt("KILL_SWITCH", **KW)
    assert s.state is SafetyState.HALTED and not s.allows_new_orders()
    assert [t.to_state for t in repo.safety_history()] == ["ACTIVE", "PAUSED", "ACTIVE", "HALTED"]
    assert h.policy_version == "safety-1" and h.at == T0


def test_idempotent_same_target_writes_nothing(repo):
    s = sup(repo)
    assert s.pause("X_X", **KW) is None  # đã PAUSED
    s.halt("KILL_SWITCH", **KW)
    assert s.halt("KILL_SWITCH", **KW) is None
    assert len(repo.safety_history()) == 1


def test_pause_never_downgrades_halted(repo):
    s = sup(repo)
    s.halt("KILL_SWITCH", **KW)
    assert s.pause("NEWS", trigger_source="fast-lane", actor="system") is None
    assert s.state is SafetyState.HALTED


@pytest.mark.parametrize("reauth", [False, None, "yes", 1])
def test_resume_from_halted_requires_reauth_and_is_audited(repo, reauth):
    # 0-C24
    s = sup(repo)
    s.halt("KILL_SWITCH", **KW)
    with pytest.raises(SafetyTransitionError, match="mật khẩu"):
        s.resume("USER_RESUME", reauthenticated=reauth, **KW)
    assert s.state is SafetyState.HALTED
    a = repo.audit()[0]
    assert (a.action, a.outcome, a.payload["reason"]) == (
        "safety.resume", "REJECTED", "HALTED_REQUIRES_REAUTH")


def test_resume_from_halted_with_reauth(repo):
    s = sup(repo)
    s.halt("KILL_SWITCH", **KW)
    s.resume("USER_RESUME", reauthenticated=True, **KW)
    assert s.state is SafetyState.ACTIVE


def test_halt_written_by_other_process_takes_effect_immediately(repo):
    # Như CLI break-glass ghi thẳng vào DB: tiến trình đang chạy thấy ngay, không chờ đồng bộ.
    a, b = sup(repo), sup(repo)
    a.resume("USER_RESUME", **KW)
    assert b.allows_new_orders()
    b.halt("BREAK_GLASS", trigger_source="cli", actor="break-glass")
    assert not a.allows_new_orders() and a.state is SafetyState.HALTED
    with pytest.raises(SafetyTransitionError):
        a.resume("USER_RESUME", **KW)


def test_write_failure_keeps_state(repo, monkeypatch):
    s = sup(repo)
    s.resume("USER_RESUME", **KW)

    def boom(_):
        raise RuntimeError("DB ghi lỗi")

    monkeypatch.setattr(repo, "append_safety", boom)
    with pytest.raises(RuntimeError):
        s.halt("KILL_SWITCH", **KW)
    monkeypatch.undo()
    assert s.state is SafetyState.ACTIVE  # không "tưởng" đã HALTED khi DB chưa ghi


def test_stale_writer_rejected(repo, monkeypatch):
    s = sup(repo)
    s.resume("USER_RESUME", **KW)
    stale = repo.last_safety()
    sup(repo).pause("NEWS", trigger_source="fast-lane", actor="system")
    # Giả lập tiến trình đọc trạng thái cũ ngay trước khi ghi.
    monkeypatch.setattr(s, "last", lambda: stale)
    with pytest.raises(StaleStateError):
        s.halt("KILL_SWITCH", **KW)
    monkeypatch.undo()
    assert s.state is SafetyState.PAUSED


def test_db_unreachable_blocks_orders(tmp_path):
    repo = SqlRepository(create_engine(f"sqlite:///{tmp_path / 'ct.db'}", poolclass=NullPool))
    repo.create_all()
    s = SafetySupervisor(repo, "safety-1", clock=lambda: T0)
    s.resume("USER_RESUME", **KW)
    assert s.allows_new_orders()
    (tmp_path / "ct.db").unlink()  # mất DB
    (tmp_path / "ct.db").mkdir()   # đường dẫn không còn là file DB
    assert s.allows_new_orders() is False


def test_unreadable_history_blocks_orders(sqlite_file_repo):
    from sqlalchemy import insert

    from crypto_trading.storage.schema import safety_transitions

    with sqlite_file_repo.engine.begin() as conn:
        conn.execute(insert(safety_transitions).values(
            transition_id="st_" + "c" * 32, prev_transition_id=None, from_state="PAUSED",
            to_state="ACTIVE", reason_code="bad code", trigger_source="x", actor="user", at=T0,
            policy_version="p"))
    assert sup(sqlite_file_repo).allows_new_orders() is False


def test_after_restart_active_becomes_paused(repo):
    sup(repo).resume("USER_RESUME", **KW)
    apply_startup(repo, clock=lambda: T0)
    assert sup(repo).state is SafetyState.PAUSED


def test_policy_version_required(repo):
    with pytest.raises(ValueError):
        SafetySupervisor(repo, "")
