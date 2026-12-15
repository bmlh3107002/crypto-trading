"""Ứng dụng FastAPI (khung — SEC-02). Thêm route mới: mặc định **cần đăng nhập** (dependency toàn
cục); route công khai phải thêm vào ``auth.web.PUBLIC_PATHS`` và sửa test liệt kê route.

Nguồn: gold_trading@72b7dd2 ``api/app.py`` (``create_app(repo)``, ``TrustedHostMiddleware``,
dependency toàn cục). Chỉ chép phần khung; route nghiệp vụ thêm ở việc tương ứng.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from crypto_trading.api import safety as safety_api
from crypto_trading.auth.web import AuthService
from crypto_trading.common.enums import SafetyState, TradingMode
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.auth import AuthConfig
from crypto_trading.modes.manager import ModeManager
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.repository import SqlRepository

SAFETY_POLICY = "safety-1"


class Health(BaseModel):
    status: str


class Status(BaseModel):
    safety: SafetyState
    mode: TradingMode
    allows_new_orders: bool


def create_app(
    repo: SqlRepository,
    auth_config: AuthConfig,
    *,
    clock: Clock = utcnow,
    verify: Callable[[object], bool] | None = None,
) -> FastAPI:
    auth = AuthService(auth_config, repo, clock=clock, verify=verify)
    safety = SafetySupervisor(repo, SAFETY_POLICY, clock=clock)
    modes = ModeManager(repo, clock=clock)

    app = FastAPI(title="Crypto Trading", docs_url=None, redoc_url=None, openapi_url=None,
                  dependencies=[Depends(auth.dependency())])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=auth_config.allowed_hosts)
    app.state.auth = auth
    app.state.safety = safety
    app.state.modes = modes

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        # Công khai cho healthcheck Docker: không lộ trạng thái nào.
        return Health(status="ok")

    @app.get("/api/status", response_model=Status)
    def status() -> Status:
        return Status(safety=safety.state, mode=modes.mode,
                      allows_new_orders=safety.allows_new_orders())

    app.include_router(auth.router())
    app.include_router(safety_api.router(repo, safety, auth, clock))
    return app
