"""CORE-02 (OpenAPI không lệch) + khởi động từ biến môi trường (DB-01: migration tự chạy)."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from crypto_trading.api.main import create_app_from_env
from crypto_trading.config.binance import ConfigError
from crypto_trading.ingestion.candle_feed import CandleFeed
from crypto_trading.ingestion.live import LiveFeed
from crypto_trading.ingestion.official_feed import OfficialFeed
from crypto_trading.ingestion.positioning import PositioningFeed
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ops.clock import ClockMonitor
from crypto_trading.ops.logging import _clear_registered_secrets_for_tests
from crypto_trading.safety.block_recorder import BlockRecorder
from crypto_trading.storage.presence import BackendPresence
from crypto_trading.storage.repository import SqlRepository
from tests.test_auth import HASH, PASSWORD
from tests.test_presence import client_count
from tests.test_records import st

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    _clear_registered_secrets_for_tests()
    # Test khởi động không gọi mạng thật (đồng hồ: Google... + Binance) — đo đồng hồ có test riêng.
    monkeypatch.setattr(ClockMonitor, "check", lambda self: self.snapshot)
    monkeypatch.setattr(CandleFeed, "run_due", lambda self: 0)
    monkeypatch.setattr(LiveFeed, "start", lambda self: None)
    monkeypatch.setattr(RulesFeed, "run_due", lambda self: 0)
    monkeypatch.setattr(PositioningFeed, "run_due", lambda self: 0)
    monkeypatch.setattr(OfficialFeed, "run_due", lambda self, source: False)
    monkeypatch.setattr(BlockRecorder, "run_once", lambda self: 0)
    yield
    _clear_registered_secrets_for_tests()


def test_openapi_json_in_sync_with_code():
    r = subprocess.run([sys.executable, "scripts/export_openapi.py", "--check"], cwd=BACKEND,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def env_for(url: str, **over: str) -> dict[str, str]:
    e = {"CT_DATABASE_URL": url, "CT_BINANCE_ENV": "TESTNET",
         "CT_PUBLIC_URL": "https://localhost:8090", "CT_DASHBOARD_PASSWORD_HASH": HASH,
         "CT_LOG_LEVEL": "WARNING"}
    e.update(over)
    return {k: v for k, v in e.items() if v != ""}


@pytest.mark.parametrize("missing", ["CT_DATABASE_URL", "CT_BINANCE_ENV", "CT_PUBLIC_URL",
                                     "CT_DASHBOARD_PASSWORD_HASH"])
def test_missing_config_refuses_to_start(missing):
    with pytest.raises(ConfigError):
        create_app_from_env(env_for("postgresql+psycopg://x:y@127.0.0.1:1/z", **{missing: ""}))


#: Đủ các luồng nền khi chưa có khóa API và chưa cài Telegram; luồng giá (``LiveFeed``) kiểm riêng.
#: Thêm hay bỏ một luồng thì sửa ở đây: thiếu một luồng là bot chạy mà không có số liệu đó.
THREADS = {"ct-clock", "ct-candle-feed", "ct-rules", "ct-spread", "ct-positioning", "ct-block-log",
           "ct-events", "ct-approver", "ct-bls_calendar", "ct-bea_calendar", "ct-fed_calendar",
           "ct-fed_news", "ct-binance_status"}


def ct_threads() -> set[str]:
    """Luồng nền của bot đang chạy; bỏ luồng của từng job vì chỉ sống vài giây."""
    return {t.name for t in threading.enumerate()
            if t.name.startswith("ct-") and not t.name.startswith("ct-job-")}


def test_fresh_db_migrated_and_app_works(pg_template, monkeypatch):
    from tests.conftest import drop_database, fresh_database

    live: list[str] = []
    monkeypatch.setattr(LiveFeed, "start", lambda self: live.append("start"))
    monkeypatch.setattr(LiveFeed, "stop", lambda self, *a: live.append("stop"))
    url = fresh_database(pg_template, template=None)  # DB rỗng, chưa migrate
    try:
        app = create_app_from_env(env_for(url))
        with TestClient(app, base_url="https://localhost:8090",
                        headers={"Origin": "https://localhost:8090"}) as c:
            assert c.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
            s = c.get("/api/status").json()
            assert (s["safety"], s["mode"], s["binance_env"]) == ("PAUSED", "PAPER", "TESTNET")
            assert s["backup"]["state"] == "DISABLED"  # chưa đặt CT_BACKUP_STATUS_DIR
            # DB-04: backend chạy thật giữ kết nối "có mặt" → lệnh khôi phục sẽ thấy.
            assert client_count(url) == 1
            assert ct_threads() == THREADS and live == ["start"]
            assert not BackendPresence.from_url(url).acquire()  # backend thứ hai không chạy được
        assert client_count(url) == 0
        assert ct_threads() == set() and live == ["start", "stop"]
        repo = SqlRepository.from_url(url)
        with repo.engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0021"
        repo.engine.dispose()
    finally:
        drop_database(pg_template, url)


@pytest.mark.parametrize("over,status,setup", [
    ({}, "OFF", "OFF"), ({"CT_ACCOUNT_API_KEY": "ngắn"}, "BAD_CONFIG", "BAD_KEY"),
    ({"CT_ACCOUNT_API_KEY": "k" * 64}, "UNREADABLE", "READY"),
])
def test_account_reading_is_optional_and_never_stops_the_app(pg_url, monkeypatch, over, status,
                                                             setup):
    from crypto_trading.account.feed import AccountFeed, ReadProblem

    once = AccountFeed._failed
    monkeypatch.setattr(AccountFeed, "run_once",
                        lambda self: once(self, ReadProblem.NETWORK, "TIMEOUT"))  # không gọi mạng
    env = {"CT_ACCOUNT_ENV": "MAINNET", "CT_ACCOUNT_API_SECRET": "s" * 64} if over else {}
    app = create_app_from_env(env_for(pg_url, **env, **over))
    with TestClient(app, base_url="https://localhost:8090",
                    headers={"Origin": "https://localhost:8090"}) as c:
        assert c.get("/api/account").status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        threading.Event().wait(0.1)
        v = c.get("/api/account").json()
        assert (v["status"], v["setup"], v["account"]) == (status, setup, None)
        assert c.get("/api/status").json()["binance_env"] == "TESTNET"  # không đổi môi trường
        on = {"ct-account", "ct-announcements"} if setup == "READY" else set()
        assert ct_threads() == THREADS | on
        # Chưa kiểm được quyền khóa → kênh thông báo chỉ đợi, chưa nối ra ngoài.
        feed = c.get("/api/official/news").json()["binance_feed"]
        assert feed["status"] == ("WAITING_KEY" if on else "OFF")
    assert ct_threads() == set()


def test_restart_applies_startup_rules(pg_url):
    repo = SqlRepository.from_url(pg_url)
    repo.append_safety(st(from_state="PAUSED", to_state="ACTIVE"))
    create_app_from_env(env_for(pg_url))
    assert repo.last_safety().to_state == "PAUSED"  # ACTIVE → PAUSED khi khởi động
    repo.engine.dispose()


@pytest.mark.parametrize("key,secret", [("", ""), ("ngắn", "ngắn"), ("x" * 64, "")])
def test_mainnet_without_valid_key_refuses_to_start(key, secret):
    # 0-C06: MAINNET mà thiếu / sai khóa → không khởi động (trước khi đụng DB).
    env = env_for("postgresql+psycopg://x:y@127.0.0.1:1/z", CT_BINANCE_ENV="MAINNET",
                  CT_BINANCE_API_KEY=key, CT_BINANCE_API_SECRET=secret)
    with pytest.raises(ConfigError) as e:
        create_app_from_env(env)
    assert "ngắn" not in str(e.value) and "x" * 32 not in str(e.value)


@pytest.mark.parametrize("raw", ["1500", "abc", "50"])
def test_bad_server_skew_refuses_to_start(raw):
    # OPS-07: ngưỡng lệch giờ sai / nới lỏng → không khởi động (trước khi đụng DB).
    with pytest.raises(ConfigError):
        create_app_from_env(env_for("postgresql+psycopg://x:y@127.0.0.1:1/z",
                                    CT_MAX_SERVER_SKEW_MS=raw))


def test_backup_dir_adds_status_and_disk(pg_url, tmp_path):
    (tmp_path / "status.json").write_text(
        '{"result": "FAILED", "finished_at": "2026-12-15T00:00:00Z"}')
    app = create_app_from_env(env_for(pg_url, CT_BACKUP_STATUS_DIR=str(tmp_path)))
    with TestClient(app, base_url="https://localhost:8090",
                    headers={"Origin": "https://localhost:8090"}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        s = c.get("/api/status").json()
    assert s["backup"]["state"] == "FAILED"
    assert s["telegram"]["setup"] == "OFF"
    assert [d["name"] for d in s["disks"]] == ["docker", "backup"]
