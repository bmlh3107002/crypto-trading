"""DB-04 / case 0-C25: kết nối "có mặt" của backend (TimescaleDB thật)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from crypto_trading.api.app import create_app
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.storage.presence import APPLICATION_NAME, BackendPresence
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.startup import StartupError
from tests.test_auth import HASH, URL


def client_count(url: str) -> int:
    admin = create_engine(make_url(url).set(database="postgres"), poolclass=NullPool)
    with admin.connect() as c:
        n = c.execute(text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = :d "
            "AND backend_type = 'client backend' AND application_name = :a"),
            {"d": make_url(url).database, "a": APPLICATION_NAME}).scalar()
    admin.dispose()
    return n


def kill_presence(url: str) -> None:
    admin = create_engine(make_url(url).set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                       "WHERE datname = :d AND application_name = :a"),
                  {"d": make_url(url).database, "a": APPLICATION_NAME})
    admin.dispose()


def test_presence_holds_connection_and_lock(pg_url):
    a, b = BackendPresence.from_url(pg_url), BackendPresence.from_url(pg_url)
    try:
        assert a.acquire() and a.held
        assert client_count(pg_url) == 1  # lệnh khôi phục sẽ thấy kết nối này
        assert not b.acquire() and not b.held  # backend thứ hai: không lấy được
        assert client_count(pg_url) == 1  # bên thua không để lại kết nối
        a.release()
        assert client_count(pg_url) == 0
        assert b.acquire()
    finally:
        a.release()
        b.release()


def test_ensure_reconnects_after_db_side_kill(pg_url):
    # DB khởi động lại / phiên bị cắt → /api/health nối lại, giữ lại khóa.
    p = BackendPresence.from_url(pg_url)
    try:
        assert p.acquire()
        kill_presence(pg_url)
        assert p.ensure()
        assert client_count(pg_url) == 1
        other = BackendPresence.from_url(pg_url)
        assert not other.acquire()
    finally:
        p.release()


def test_ensure_never_raises_when_db_unreachable():
    p = BackendPresence.from_url("postgresql+psycopg://x:y@127.0.0.1:1/z")
    assert p.ensure() is False


def test_sqlite_is_noop(sqlite_file_repo):
    p = BackendPresence(sqlite_file_repo.engine)
    assert p.acquire() and p.ensure() and not p.held


def app_for(url: str, presence: BackendPresence):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    repo = SqlRepository(create_engine(url, poolclass=NullPool))
    return create_app(repo, cfg, binance_env="TESTNET", presence=presence)


def test_second_backend_refuses_to_start(pg_url):
    first = app_for(pg_url, BackendPresence.from_url(pg_url))
    second = app_for(pg_url, BackendPresence.from_url(pg_url))
    with TestClient(first, base_url=URL):
        assert client_count(pg_url) == 1
        with pytest.raises(StartupError), TestClient(second, base_url=URL):
            pass
    assert client_count(pg_url) == 0  # tắt backend → nhả kết nối có mặt


def test_health_restores_presence(pg_url):
    app = app_for(pg_url, BackendPresence.from_url(pg_url))
    with TestClient(app, base_url=URL) as c:
        kill_presence(pg_url)
        assert client_count(pg_url) == 0
        assert c.get("/api/health").status_code == 200
        assert client_count(pg_url) == 1
