"""Ứng dụng FastAPI (khung — SEC-02). Thêm route mới: mặc định **cần đăng nhập** (dependency toàn
cục); route công khai phải thêm vào ``auth.web.PUBLIC_PATHS`` và sửa test liệt kê route.

Nguồn: gold_trading@72b7dd2 ``api/app.py`` (``create_app(repo)``, ``TrustedHostMiddleware``,
dependency toàn cục). Chỉ chép phần khung; route nghiệp vụ thêm ở việc tương ứng.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from crypto_trading.api import safety as safety_api
from crypto_trading.auth.web import AuthService
from crypto_trading.common.enums import BinanceEnv, SafetyState, TradingMode
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.auth import AuthConfig
from crypto_trading.modes.manager import ModeManager
from crypto_trading.ops.key_monitor import KeyCheckMonitor, KeyCheckSnapshot, KeyCheckView
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.repository import SqlRepository

SAFETY_POLICY = "safety-1"


class Health(BaseModel):
    status: str


class Status(BaseModel):
    safety: SafetyState
    mode: TradingMode
    allows_new_orders: bool
    binance_env: BinanceEnv
    #: Kết quả kiểm quyền khóa lần gần nhất (SEC-04). ``NOT_RUN`` = chưa chạy, ``RUNNING`` = đang
    #: chạy lần đầu. Mã lý do / cảnh báo (không chứa bí mật) để Dashboard giải thích.
    api_key_check: KeyCheckView
    api_key_reasons: list[str]
    api_key_warnings: list[str]
    #: Nguồn dữ liệu giá. GĐ0 chưa nạp giá → ``NONE`` (không bao giờ giả là có).
    market_data: Literal["NONE", "SAMPLE", "BINANCE"]


def create_app(
    repo: SqlRepository,
    auth_config: AuthConfig,
    *,
    binance_env: BinanceEnv,
    clock: Clock = utcnow,
    verify: Callable[[object], bool] | None = None,
    key_monitor: KeyCheckMonitor | None = None,
) -> FastAPI:
    auth = AuthService(auth_config, repo, clock=clock, verify=verify)
    safety = SafetySupervisor(repo, SAFETY_POLICY, clock=clock)
    modes = ModeManager(repo, clock=clock)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if key_monitor is not None:
            key_monitor.start()
        try:
            yield
        finally:
            if key_monitor is not None:
                key_monitor.stop()

    app = FastAPI(title="Crypto Trading", docs_url=None, redoc_url=None, openapi_url=None,
                  dependencies=[Depends(auth.dependency())], lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=auth_config.allowed_hosts)
    app.state.auth = auth
    app.state.safety = safety
    app.state.modes = modes
    app.state.binance_env = BinanceEnv(binance_env)
    app.state.key_monitor = key_monitor

    def key_snapshot() -> KeyCheckSnapshot:
        return key_monitor.snapshot if key_monitor is not None else KeyCheckSnapshot("NOT_RUN")

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        # Công khai cho healthcheck Docker: không lộ trạng thái nào.
        return Health(status="ok")

    @app.get("/api/status", response_model=Status)
    def status() -> Status:
        key = key_snapshot()
        return Status(safety=safety.state, mode=modes.mode,
                      allows_new_orders=safety.allows_new_orders(),
                      binance_env=app.state.binance_env, api_key_check=key.status,
                      api_key_reasons=list(key.reasons), api_key_warnings=list(key.warnings),
                      market_data="NONE")

    app.include_router(auth.router())
    app.include_router(safety_api.router(repo, safety, auth, clock))
    return app
