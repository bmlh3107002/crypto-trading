"""Alembic env. URL lấy từ ``sqlalchemy.url`` (test truyền vào) hoặc biến ``CT_DATABASE_URL``.

Không bao giờ in URL (chứa mật khẩu DB)."""

import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from crypto_trading.storage.schema import metadata

url = context.config.get_main_option("sqlalchemy.url") or os.environ.get("CT_DATABASE_URL")
if not url:
    raise SystemExit("CT_DATABASE_URL chưa được đặt")


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=NullPool)  # không giữ kết nối sau khi xong
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations_online()
