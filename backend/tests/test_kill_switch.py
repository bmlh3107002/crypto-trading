"""SAF-02 (API kill switch) + SAF-03 (CLI break-glass) — case 0-C23, 0-C24.

Chạy trên cả SQLite và TimescaleDB thật."""

from __future__ import annotations

import ast
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.safety import break_glass as bg
from crypto_trading.storage.repository import StaleStateError
from tests.test_auth import HASH, PASSWORD, URL, Clock


@pytest.fixture(params=["sqlite_file_repo", "pg_repo"])
def repo(request):
    return request.getfixturevalue(request.param)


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


def cmd(c, action):
    return c.post("/api/safety", json={"action": action})


# --- SAF-02 -------------------------------------------------------------------------------


def test_requires_login(repo, clock):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    with TestClient(create_app(repo, cfg, clock=clock, binance_env="TESTNET"), base_url=URL,
                    headers={"Origin": URL}) as c:
        assert c.get("/api/safety").status_code == 401
        assert cmd(c, "HALT").status_code == 401
    assert repo.safety_history() == []


def test_resume_pause_halt_without_reauth_except_leaving_halted(client, repo):
    assert cmd(client, "RESUME").json()["state"] == "ACTIVE"
    assert cmd(client, "PAUSE").json()["state"] == "PAUSED"
    cmd(client, "RESUME")
    r = cmd(client, "HALT")  # dừng không cần nhập lại mật khẩu
    assert r.status_code == 200 and r.json()["state"] == "HALTED"
    assert r.json()["allows_new_orders"] is False
    reasons = [t.reason_code for t in repo.safety_history()]
    assert reasons == ["USER_RESUME", "USER_PAUSE", "USER_RESUME", "KILL_SWITCH"]
    assert all(t.actor == "user" and t.trigger_source == "dashboard"
               for t in repo.safety_history())


def test_leave_halted_requires_fresh_reauth_once(client, repo, clock):
    # 0-C24
    cmd(client, "HALT")
    r = cmd(client, "RESUME")
    assert r.status_code == 403 and "mật khẩu" in r.json()["detail"]
    assert client.get("/api/safety").json()["state"] == "HALTED"
    assert client.post("/api/auth/reauth", json={"password": PASSWORD}).status_code == 200
    assert cmd(client, "RESUME").json()["state"] == "ACTIVE"
    cmd(client, "HALT")
    assert cmd(client, "RESUME").status_code == 403  # lần nhập lại đã dùng
    client.post("/api/auth/reauth", json={"password": PASSWORD})
    clock.t += timedelta(minutes=6)
    assert cmd(client, "RESUME").status_code == 403  # quá hạn 5 phút
    rejected = [a for a in repo.audit() if a.outcome == "REJECTED"]
    assert rejected and all(a.payload.get("reason") == "HALTED_REQUIRES_REAUTH" for a in rejected)


def test_reauth_not_consumed_when_not_halted(client):
    client.post("/api/auth/reauth", json={"password": PASSWORD})
    cmd(client, "RESUME")  # PAUSED → ACTIVE: không cần, không tiêu thụ
    cmd(client, "HALT")
    assert cmd(client, "RESUME").json()["state"] == "ACTIVE"


def test_pause_does_not_downgrade_halted_and_is_noop(client, repo):
    cmd(client, "HALT")
    r = cmd(client, "PAUSE")
    assert r.json()["state"] == "HALTED"
    assert repo.audit()[0].outcome == "NOOP"


def test_halt_idempotent(client, repo):
    cmd(client, "HALT")
    cmd(client, "HALT")
    assert len(repo.safety_history()) == 1
    assert [a.outcome for a in repo.audit()[:2]] == ["NOOP", "ACCEPTED"]


@pytest.mark.parametrize("body", [{}, {"action": "halt"}, {"action": "ACTIVE"},
                                  {"action": "HALT", "reason_code": "X_Y"},
                                  {"action": "RESUME", "reauthenticated": True}])
def test_bad_body_rejected(client, repo, body):
    # Không có đường tự khai "đã nhập lại mật khẩu" hay tự đặt mã lý do.
    assert client.post("/api/safety", json=body).status_code == 422
    assert repo.safety_history() == []


def test_bad_origin_cannot_halt_or_resume(client, repo):
    r = client.post("/api/safety", json={"action": "RESUME"},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and repo.safety_history() == []


def test_stale_write_409(client, monkeypatch):
    sup = client.app.state.safety

    def stale(*a, **k):
        raise StaleStateError("x")

    monkeypatch.setattr(sup, "halt", stale)
    assert cmd(client, "HALT").status_code == 409


# --- SAF-03 -------------------------------------------------------------------------------


@pytest.mark.parametrize("raw,code", [
    (None, "BREAK_GLASS"), ("", "BREAK_GLASS"), ("web down", "BREAK_GLASS_WEB_DOWN"),
    ("BREAK_GLASS", "BREAK_GLASS"), ("break_glass_db", "BREAK_GLASS_DB"),
    ("x\nFAKE_LINE", "BREAK_GLASS_X_FAKE_LINE"), ("đĩa đầy!!", "BREAK_GLASS_A_Y"),
    ("a" * 200, "BREAK_GLASS_" + "A" * 52),
])
def test_reason_code_sanitized(raw, code):
    assert bg.reason_code(raw) == code


def test_cli_halt_and_status(repo, capsys):
    assert bg.main(["status"], repo=repo) == 0
    assert "PAUSED" in capsys.readouterr().out
    assert bg.main(["halt", "--reason", "web down"], repo=repo) == 0
    assert "Đã HALTED" in capsys.readouterr().out
    last = repo.last_safety()
    assert (last.to_state, last.actor, last.trigger_source, last.reason_code) == (
        "HALTED", "break-glass", "cli", "BREAK_GLASS_WEB_DOWN")
    assert bg.main(["halt"], repo=repo) == 0
    assert "Vẫn HALTED" in capsys.readouterr().out
    assert len(repo.safety_history()) == 1


def test_cli_halt_seen_immediately_by_running_app(client, repo):
    # 0-C23: web đang chạy ACTIVE, CLI HALT → app thấy ngay (Safety đọc DB mỗi lần).
    cmd(client, "RESUME")
    assert client.get("/api/status").json()["allows_new_orders"] is True
    assert bg.main(["halt"], repo=repo) == 0
    s = client.get("/api/status").json()
    assert s["safety"] == "HALTED" and s["allows_new_orders"] is False
    assert cmd(client, "RESUME").status_code == 403  # vẫn cần nhập lại mật khẩu


def test_cli_retries_on_concurrent_write(repo, monkeypatch, capsys):
    from crypto_trading.safety.supervisor import SafetySupervisor

    real = SafetySupervisor.halt
    calls = {"n": 0}

    def flaky(self, *a, **k):
        calls["n"] += 1
        if calls["n"] < 3:
            raise StaleStateError("x")
        return real(self, *a, **k)

    monkeypatch.setattr(SafetySupervisor, "halt", flaky)
    assert bg.main(["halt"], repo=repo) == 0 and calls["n"] == 3


def test_cli_db_error_reported_without_details(repo, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("postgresql://ct:secretpw@db/ct")

    monkeypatch.setattr(repo, "last_safety", boom)
    assert bg.main(["halt"], repo=repo) == 1
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "secretpw" not in err


def test_cli_missing_db_url(monkeypatch, capsys):
    monkeypatch.delenv(bg.DB_VAR, raising=False)
    assert bg.main(["status"]) == 2


@pytest.mark.parametrize("argv", [["resume"], ["halt", "--resume"], ["mode", "LIVE"], []])
def test_cli_has_no_way_to_resume_or_change_mode(repo, argv):
    with pytest.raises(SystemExit):
        bg.main(argv, repo=repo)


def test_source_contains_no_unsafe_calls():
    tree = ast.parse(Path(bg.__file__).read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    for bad in ("resume", "set_mode", "ACTIVE", "ModeManager", "LIVE", "pause", "append_mode"):
        assert bad not in names, bad
