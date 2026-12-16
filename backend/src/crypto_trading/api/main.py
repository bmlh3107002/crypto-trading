"""Dựng app từ biến môi trường — dùng cho ``uvicorn --factory`` (dev và Docker).

    uvicorn --factory crypto_trading.api.main:create_app_from_env

Trình tự khởi động (mặc định an toàn):
1. Đọc cấu hình: ``CT_DATABASE_URL``, ``CT_BINANCE_ENV``, ``CT_PUBLIC_URL``,
   ``CT_DASHBOARD_PASSWORD_HASH``. Thiếu / sai → không khởi động (0-C06).
2. Log JSON có che bí mật.
3. Chạy migration Alembic tới ``head`` (DB-01).
4. Quy tắc khôi phục (DB-03): ACTIVE → PAUSED, HALTED giữ, mode → PAPER; lịch sử Safety hỏng → dừng.

5. MAINNET: khóa Binance bắt buộc có và đúng định dạng (không thì không khởi động).
6. Kiểm quyền khóa (SEC-04) ở luồng nền khi app lên: ``FAILED`` / 418 → HALT; ``UNKNOWN`` → thử lại
   có backoff (``ops/key_monitor.py``).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

from fastapi import FastAPI

from crypto_trading.api.app import SAFETY_POLICY, create_app
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config.auth import load_auth_config
from crypto_trading.config.binance import ConfigError, load_binance_env, load_credentials
from crypto_trading.ops.key_monitor import KeyCheckMonitor, binance_key_check
from crypto_trading.ops.logging import configure_logging
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.startup import apply_startup

DB_VAR = "CT_DATABASE_URL"
ALEMBIC_VAR = "CT_ALEMBIC_INI"
log = logging.getLogger("crypto_trading.startup")


def _alembic_ini(env: Mapping[str, str]) -> Path:
    p = Path(env.get(ALEMBIC_VAR) or Path(__file__).resolve().parents[3] / "alembic.ini")
    if not p.is_file():
        raise ConfigError(f"Không thấy alembic.ini ({ALEMBIC_VAR})")
    return p


def migrate(url: str, ini: Path) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def create_app_from_env(env: Mapping[str, str] | None = None) -> FastAPI:
    env = os.environ if env is None else env
    configure_logging(env.get("CT_LOG_LEVEL", "INFO"))
    url = env.get(DB_VAR)
    if not url:
        raise ConfigError(f"Thiếu {DB_VAR}")
    benv = load_binance_env(env)
    auth_cfg = load_auth_config(env)
    if benv is BinanceEnv.MAINNET:
        load_credentials(env)  # thiếu / sai định dạng → ConfigError, không khởi động (0-C06)
    migrate(url, _alembic_ini(env))
    repo = SqlRepository.from_url(url)
    result = apply_startup(repo)
    log.info("khởi động", extra={"safety": result.safety.value, "mode": result.mode.value,
                                  "binance_env": benv.value})
    safety = SafetySupervisor(repo, SAFETY_POLICY)
    monitor = KeyCheckMonitor(binance_key_check(env, benv, safety), safety)
    return create_app(repo, auth_cfg, binance_env=benv, key_monitor=monitor)
