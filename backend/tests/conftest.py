"""Fixture dùng chung.

- ``sqlite_file_repo``: repository trên SQLite (file tạm) (nhanh, không có trigger chỉ-thêm).
- ``pg_repo`` / ``pg_url``: mỗi test một database **TimescaleDB thật** mới, dựng từ template đã chạy
  Alembic. Cần ``CT_TEST_DATABASE_URL`` (vd. container ``ct-test-db``). Thiếu biến → test bị bỏ qua,
  **trừ khi** ``CT_REQUIRE_PG_TESTS=1`` (CI) → báo lỗi, không lặng lẽ bỏ qua.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from crypto_trading.storage.repository import SqlRepository

T0 = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)
# Theo tiến trình: nhiều pytest chạy song song trên cùng một server không giẫm lên nhau.
TEMPLATE_DB = f"ct_test_template_{os.getpid()}"


@pytest.fixture
def sqlite_file_repo(tmp_path) -> SqlRepository:
    repo = SqlRepository(create_engine(f"sqlite:///{tmp_path / 'ct.db'}", poolclass=NullPool))
    repo.create_all()
    return repo


def _base_url() -> str | None:
    url = os.environ.get("CT_TEST_DATABASE_URL")
    if not url:
        if os.environ.get("CT_REQUIRE_PG_TESTS") == "1":
            pytest.fail("CT_REQUIRE_PG_TESTS=1 nhưng thiếu CT_TEST_DATABASE_URL")
        pytest.skip("cần CT_TEST_DATABASE_URL (TimescaleDB thật)")
    return url


def _admin_engine(url: str):
    return create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT",
                         poolclass=NullPool)


def migrate(url: str, revision: str = "head") -> None:
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, revision)


def fresh_database(base_url: str, *, template: str | None) -> str:
    name = f"ct_t_{uuid.uuid4().hex[:12]}"
    admin = _admin_engine(base_url)
    with admin.connect() as conn:
        tpl = f" TEMPLATE {template}" if template else ""
        conn.execute(text(f'CREATE DATABASE "{name}"{tpl}'))
    admin.dispose()
    return make_url(base_url).set(database=name).render_as_string(hide_password=False)


def drop_database(base_url: str, url: str) -> None:
    name = make_url(url).database
    admin = _admin_engine(base_url)
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture(scope="session")
def pg_template() -> Iterator[str]:
    base = _base_url()
    admin = _admin_engine(base)
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEMPLATE_DB}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{TEMPLATE_DB}"'))
    admin.dispose()
    tpl_url = make_url(base).set(database=TEMPLATE_DB).render_as_string(hide_password=False)
    migrate(tpl_url)
    # Không cho phiên nào (kể cả tiến trình nền TimescaleDB) bám vào DB mẫu → CREATE ... TEMPLATE.
    admin = _admin_engine(base)
    with admin.connect() as conn:
        conn.execute(text(f'ALTER DATABASE "{TEMPLATE_DB}" ALLOW_CONNECTIONS false'))
        conn.execute(text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = :d AND pid <> pg_backend_pid()"), {"d": TEMPLATE_DB})
    admin.dispose()
    yield base
    drop_database(base, tpl_url)


@pytest.fixture
def pg_url(pg_template: str) -> Iterator[str]:
    url = fresh_database(pg_template, template=TEMPLATE_DB)
    yield url
    drop_database(pg_template, url)


@pytest.fixture
def pg_repo(pg_url: str) -> Iterator[SqlRepository]:
    repo = SqlRepository(create_engine(pg_url, poolclass=NullPool))
    yield repo
    repo.engine.dispose()
