"""OPS-08: theo dõi ổ đĩa + DB không ghi được → báo rõ, không mất dữ liệu đã ghi."""

from __future__ import annotations

import io
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from crypto_trading.api.app import DB_ERROR_DETAIL, create_app
from crypto_trading.common.enums import SafetyState
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ops.disk import DISK_WARN_PCT, disk_usage
from crypto_trading.ops.logging import configure_logging
from crypto_trading.safety.supervisor import SafetySupervisor
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_records import st

GB = 10**9


def fake(total, used, free):
    return lambda path: SimpleNamespace(total=total, used=used, free=free)


# --- ổ đĩa ---------------------------------------------------------------------------------------


def test_disk_threshold_hand_computed():
    assert DISK_WARN_PCT == 85.0
    ok = disk_usage("d", "/", fake(100 * GB, 85 * GB, 15 * GB))
    assert (ok.state, ok.used_pct, ok.free_gb) == ("OK", 85.0, 15.0)  # đúng 85 % chưa cảnh báo
    warn = disk_usage("d", "/", fake(100 * GB, 86 * GB, 14 * GB))
    assert (warn.state, warn.used_pct, warn.free_gb) == ("WARN", 86.0, 14.0)
    full = disk_usage("d", "/", fake(250 * GB, 250 * GB, 0))
    assert (full.state, full.used_pct, full.free_gb) == ("WARN", 100.0, 0.0)


def test_disk_rounding():
    d = disk_usage("d", "/", fake(3 * GB, 2 * GB, 1 * GB))
    assert d.used_pct == 66.7 and d.free_gb == 1.0


@pytest.mark.parametrize("usage", [
    fake(0, 0, 0), fake(100, 101, 0), fake(100, -1, 0), fake(100, 10, 200), fake(100, 10, -5),
    fake("x", 1, 1), lambda p: object(),
])
def test_disk_nonsense_is_unknown(usage):
    d = disk_usage("d", "/", usage)
    assert (d.state, d.used_pct, d.free_gb) == ("UNKNOWN", None, None)


def test_disk_error_is_unknown_not_ok(tmp_path):
    def boom(path):
        raise OSError("không đọc được")
    assert disk_usage("d", "/", boom).state == "UNKNOWN"
    assert disk_usage("d", tmp_path / "không-tồn-tại").state == "UNKNOWN"


def test_disk_real_root():
    d = disk_usage("docker", "/")
    assert d.state in ("OK", "WARN") and 0 <= d.used_pct <= 100 and d.free_gb >= 0


# --- qua API -------------------------------------------------------------------------------------


@pytest.fixture
def make_client():
    clients = []

    def make(repo, **kw):
        cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
        app = create_app(repo, cfg, binance_env="TESTNET", **kw)
        c = TestClient(app, base_url=URL, headers={"Origin": URL})
        c.__enter__()
        clients.append(c)
        assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)


def test_status_lists_disks(sqlite_file_repo, make_client, tmp_path):
    c = make_client(sqlite_file_repo,
                    disk_paths=(("docker", "/"), ("mất", str(tmp_path / "không-có"))))
    disks = c.get("/api/status").json()["disks"]
    assert [d["name"] for d in disks] == ["docker", "mất"]
    assert disks[0]["state"] in ("OK", "WARN")
    assert disks[1] == {"name": "mất", "state": "UNKNOWN", "used_pct": None, "free_gb": None}


def seed_history(repo) -> None:
    # Lịch sử thật (2 sự kiện) — pause từ trạng thái đầu PAUSED là NOOP, không ghi gì.
    s = SafetySupervisor(repo, "safety-1")
    s.resume("SEED_RESUME", trigger_source="t", actor="system")
    s.pause("SEED_PAUSE", trigger_source="t", actor="system")


def disk_full(*a, **k):
    raise OperationalError("INSERT ...", {"secret_param": "x"},
                           Exception("could not extend file: No space left on device"))


def test_halt_db_write_failure_clear_503_and_nothing_lost(sqlite_file_repo, make_client,
                                                          monkeypatch):
    # Có sẵn lịch sử → ghi hỏng không được làm mất / đổi lịch sử đó.
    seed_history(sqlite_file_repo)
    before = sqlite_file_repo.safety_history()
    assert len(before) == 2
    c = make_client(sqlite_file_repo)
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    try:
        monkeypatch.setattr(sqlite_file_repo, "append_safety", disk_full)
        r = c.post("/api/safety", json={"action": "HALT"})
    finally:
        logging.getLogger().handlers.clear()
    assert r.status_code == 503 and r.json()["detail"] == DB_ERROR_DETAIL
    assert "CHƯA có hiệu lực" in r.json()["detail"]
    monkeypatch.undo()
    assert sqlite_file_repo.safety_history() == before
    assert c.get("/api/status").json()["safety"] == "PAUSED"  # không giả là đã HALT
    logs = [json.loads(line) for line in buf.getvalue().splitlines()]
    crit = [r for r in logs if r["level"] == "CRITICAL"]
    assert crit and crit[0]["error_type"] == "OperationalError"
    assert "secret_param" not in buf.getvalue() and "INSERT" not in buf.getvalue()


def test_db_read_failure_on_status_is_503_not_fake_state(sqlite_file_repo, make_client,
                                                         monkeypatch):
    c = make_client(sqlite_file_repo)
    monkeypatch.setattr(sqlite_file_repo, "last_safety", disk_full)
    r = c.get("/api/status")
    assert r.status_code == 503 and r.json()["detail"] == DB_ERROR_DETAIL


def test_halt_on_real_timescaledb_disk_full(pg_repo, make_client):
    # Giả lập đĩa đầy thật ở DB (SQLSTATE 53100 disk_full) bằng trigger tạm.
    seed_history(pg_repo)
    before = pg_repo.safety_history()
    assert len(before) == 2
    with pg_repo.engine.begin() as conn:
        conn.execute(text(
            "CREATE FUNCTION ct_test_disk_full() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN RAISE EXCEPTION 'could not extend file' USING ERRCODE = 'disk_full'; END $$"))
        conn.execute(text(
            "CREATE TRIGGER ct_test_disk_full BEFORE INSERT ON safety_transitions "
            "FOR EACH ROW EXECUTE FUNCTION ct_test_disk_full()"))
    c = make_client(pg_repo)
    r = c.post("/api/safety", json={"action": "HALT"})
    assert r.status_code == 503 and r.json()["detail"] == DB_ERROR_DETAIL
    assert pg_repo.safety_history() == before
    assert c.get("/api/status").json()["safety"] == "PAUSED"
    # Hết "đầy" → ghi lại bình thường, lịch sử cũ còn nguyên.
    with pg_repo.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER ct_test_disk_full ON safety_transitions"))
    r = c.post("/api/safety", json={"action": "HALT"})
    assert r.status_code == 200 and r.json()["state"] == SafetyState.HALTED.value
    after = pg_repo.safety_history()
    assert len(after) == len(before) + 1 and after[:-1] == before  # cũ → mới
    assert st  # (fixture dữ liệu dùng chung)
