"""DB-02: contract bản ghi vận hành — từ chối dữ liệu sai trước khi tới DB."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from crypto_trading.common.ids import new_id
from crypto_trading.contracts.records import AuditEntry, LoginEvent, ModeChange, SafetyTransition
from tests.conftest import T0


def st(**kw) -> SafetyTransition:
    base = dict(transition_id=new_id("st"), prev_transition_id=None, from_state="PAUSED",
                to_state="ACTIVE", reason_code="USER_RESUME", trigger_source="dashboard",
                actor="user", at=T0, policy_version="safety-1")
    base.update(kw)
    return SafetyTransition(**base)


def mc(**kw) -> ModeChange:
    base = dict(change_id=new_id("mc"), prev_change_id=None, from_mode="PAPER", to_mode="SHADOW",
                reason_code="USER_REQUEST", actor="user", at=T0)
    base.update(kw)
    return ModeChange(**base)


def test_valid_records():
    assert st().to_state == "ACTIVE"
    assert mc().to_mode == "SHADOW"
    AuditEntry(at=T0, actor="system", action="mode.startup", outcome="ACCEPTED")
    LoginEvent(at=T0, outcome="FAILURE", client="100.64.0.7", reason_code="BAD_PASSWORD")


def test_no_op_transition_rejected():
    with pytest.raises(ValidationError, match="from_state"):
        st(from_state="PAUSED", to_state="PAUSED")
    with pytest.raises(ValidationError, match="from_mode"):
        mc(from_mode="PAPER", to_mode="PAPER")


def test_self_chained_event_rejected():
    i = new_id("st")
    with pytest.raises(ValidationError, match="chính nó"):
        st(transition_id=i, prev_transition_id=i)


@pytest.mark.parametrize("bad", ["", "st", "st_123", "ST_" + "a" * 32, "st_" + "g" * 32,
                                 "st_" + "a" * 32 + "\n"])
def test_bad_ids_rejected(bad):
    with pytest.raises(ValidationError):
        st(transition_id=bad)


@pytest.mark.parametrize("field,bad", [
    ("reason_code", "startup"), ("reason_code", "A"), ("reason_code", "X\nFAKE"),
    ("trigger_source", "Dashboard"), ("trigger_source", "a b"),
    ("actor", ""), ("actor", "User"), ("actor", "user\nadmin"), ("actor", "a" * 65),
    ("policy_version", ""), ("policy_version", "v 1"), ("policy_version", "v1\n"),
    ("from_state", "active"), ("to_state", "RUNNING"),
])
def test_safety_fields_rejected(field, bad):
    with pytest.raises(ValidationError):
        st(**{field: bad})


@pytest.mark.parametrize("field,bad", [
    ("action", "Mode.Startup"), ("action", "mode..x"), ("action", "a" * 65),
    ("outcome", "OK"), ("detail", "dòng 1\ndòng giả"), ("detail", "x" * 513),
])
def test_audit_fields_rejected(field, bad):
    with pytest.raises(ValidationError):
        AuditEntry(**{"at": T0, "actor": "system", "action": "mode.startup",
                      "outcome": "ACCEPTED", field: bad})


@pytest.mark.parametrize("field,bad", [
    ("client", "1.2.3.4\nX"), ("client", "a" * 65), ("client", "<script>"),
    ("outcome", "OK"), ("reason_code", "bad pw"),
])
def test_login_fields_rejected(field, bad):
    with pytest.raises(ValidationError):
        LoginEvent(**{"at": T0, "outcome": "FAILURE", "client": "100.64.0.7", field: bad})


def test_login_event_has_no_password_field():
    # Không bao giờ có chỗ để lỡ ghi mật khẩu / băm mật khẩu.
    assert not {"password", "password_hash", "secret"} & set(LoginEvent.model_fields)
    with pytest.raises(ValidationError):
        LoginEvent(at=T0, outcome="FAILURE", client="x", password="hunter2")
