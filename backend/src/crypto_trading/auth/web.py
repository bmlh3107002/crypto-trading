"""Đăng nhập một mật khẩu + bảo vệ mọi API (SEC-01, SEC-02; case 0-C07..0-C10).

Nguồn: gold_trading@72b7dd2 ``auth/web.py`` (``PUBLIC_PATHS``, ``check_origin``, dependency toàn
cục, cookie ``__Host-`` ``HttpOnly; Secure; SameSite=Strict``, ``principal``). Bỏ Keycloak / OIDC /
vai trò (DEC-07).

- Mọi route cần phiên, trừ ``PUBLIC_PATHS``. Test liệt kê route để chắc không route nào lọt.
- Request ghi (POST/PUT/PATCH/DELETE) — **kể cả đăng nhập** — phải có ``Origin`` đúng
  ``CT_PUBLIC_URL`` (chống CSRF, kể cả "login CSRF"); Host lạ bị ``TrustedHostMiddleware`` chặn
  (DNS rebinding).
- Sai mật khẩu → 401 thông điệp chung; sai nhiều lần → khóa tạm (423), trong lúc khóa không kiểm
  mật khẩu. Mọi lần đăng nhập (đúng / sai / bị khóa) ghi ``login_events``; không bao giờ ghi
  mật khẩu.
- ``POST /api/auth/reauth``: nhập lại mật khẩu cho thao tác nguy hiểm; hiệu lực ``reauth_window``,
  dùng một lần (``require_reauth``).
"""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from crypto_trading.auth.sessions import LoginThrottle, Session, SessionStore
from crypto_trading.common.enums import AuditOutcome, LoginOutcome
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.auth import AuthConfig
from crypto_trading.contracts.records import AuditEntry, LoginEvent
from crypto_trading.security.password import MAX_PASSWORD_LEN, verify_password
from crypto_trading.storage.repository import SqlRepository

log = logging.getLogger("crypto_trading.auth")

SESSION_COOKIE = "__Host-ct_session"
PUBLIC_PATHS = frozenset({"/api/health", "/api/auth/login"})
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LEN, repr=False)


class AuthStatus(BaseModel):
    authenticated: bool


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS


def _client(request: Request) -> str:
    host = request.client.host if request.client else ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return "unknown"


class AuthService:
    def __init__(self, config: AuthConfig, repo: SqlRepository, *, clock: Clock = utcnow,
                 verify: Callable[[object], bool] | None = None) -> None:
        self.config = config
        self.repo = repo
        self.clock = clock
        self.store = SessionStore(idle=config.session_idle, max_age=config.session_max)
        self.throttle = LoginThrottle(after=config.lockout_after, base=config.lockout_base,
                                      max_lock=config.lockout_max)
        self._verify = verify or (lambda pw: verify_password(pw, config.password_hash))

    # --- ghi sự kiện (lỗi ghi không được đổi kết quả) -----------------------------------------

    def _login_event(self, request: Request, outcome: LoginOutcome, reason: str | None) -> None:
        try:
            self.repo.append_login(LoginEvent(at=self.clock(), outcome=outcome,
                                              client=_client(request), reason_code=reason))
        except Exception:
            log.error("không ghi được login_events", extra={"outcome": outcome.value})

    def _audit(self, action: str, outcome: AuditOutcome, payload: dict) -> None:
        try:
            self.repo.append_audit(AuditEntry(at=self.clock(), actor="anonymous" if
                                              outcome is AuditOutcome.REJECTED else "user",
                                              action=action, outcome=outcome, payload=payload))
        except Exception:
            log.error("không ghi được audit", extra={"action": action})

    # --- kiểm mỗi request ---------------------------------------------------------------------

    def check_origin(self, request: Request) -> None:
        if request.method not in UNSAFE_METHODS:
            return
        origin = request.headers.get("origin")
        if origin is None or origin.rstrip("/") != self.config.origin:
            self._audit("access.csrf_blocked", AuditOutcome.REJECTED,
                        {"path": request.url.path[:200], "origin": (origin or "")[:200]})
            raise HTTPException(403, "Origin không hợp lệ")

    def session(self, request: Request) -> Session:
        s = self.store.get(request.cookies.get(SESSION_COOKIE), self.clock())
        if s is None:
            raise HTTPException(401, "Chưa đăng nhập hoặc phiên đã hết hạn")
        return s

    def dependency(self) -> Callable[[Request], None]:
        """Dependency toàn cục: route không công khai phải có phiên; request ghi phải đúng Origin
        (kiểm Origin cả với route công khai — đăng nhập)."""

        def require(request: Request) -> None:
            if not is_public(request.url.path):
                request.state.session = self.session(request)
            self.check_origin(request)

        return require

    def require_reauth(self, request: Request) -> bool:
        """Dùng ở endpoint nguy hiểm: ``True`` nếu vừa nhập lại mật khẩu (tiêu thụ luôn)."""
        s = getattr(request.state, "session", None)
        if s is None:
            return False
        return self.store.consume_reauth(s, self.clock(), self.config.reauth_window)

    # --- kiểm mật khẩu có khóa tạm ------------------------------------------------------------

    def _check_password(self, request: Request, password: str, purpose: str) -> None:
        now = self.clock()
        wait = self.throttle.locked_for(now)
        if wait is not None:
            self._login_event(request, LoginOutcome.LOCKED_OUT, "LOCKED")
            raise HTTPException(423, f"Tạm khóa do sai nhiều lần, thử lại sau "
                                     f"{int(wait.total_seconds()) + 1} giây")
        if not self._verify(password):
            locked = self.throttle.failure(now)
            self._login_event(request, LoginOutcome.FAILURE,
                              "BAD_PASSWORD" if purpose == "login" else "BAD_REAUTH")
            if locked is not None:
                raise HTTPException(423, f"Tạm khóa do sai nhiều lần, thử lại sau "
                                         f"{int(locked.total_seconds())} giây")
            raise HTTPException(401, "Sai mật khẩu")
        self.throttle.success()
        self._login_event(request, LoginOutcome.SUCCESS,
                          None if purpose == "login" else "REAUTH")

    # --- route --------------------------------------------------------------------------------

    def _set_cookie(self, resp: Response, value: str) -> None:
        resp.set_cookie(SESSION_COOKIE, value, max_age=int(self.config.session_max.total_seconds()),
                        path="/", secure=True, httponly=True, samesite="strict")

    def router(self) -> APIRouter:
        r = APIRouter(prefix="/api/auth", tags=["auth"])

        @r.post("/login", response_model=AuthStatus)
        def login(body: PasswordIn, request: Request, response: Response) -> AuthStatus:
            self._check_password(request, body.password, "login")
            # Phiên cũ trong cookie (nếu có) bị hủy → chống cố định phiên.
            self.store.delete(request.cookies.get(SESSION_COOKIE))
            self._set_cookie(response, self.store.create(self.clock()))
            return AuthStatus(authenticated=True)

        @r.post("/logout", response_model=AuthStatus)
        def logout(request: Request, response: Response) -> AuthStatus:
            self.store.delete(request.cookies.get(SESSION_COOKIE))
            response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True,
                                   samesite="strict")
            return AuthStatus(authenticated=False)

        @r.get("/me", response_model=AuthStatus)
        def me() -> AuthStatus:
            return AuthStatus(authenticated=True)  # tới được đây = đã qua dependency

        @r.post("/reauth", response_model=AuthStatus)
        def reauth(body: PasswordIn, request: Request) -> AuthStatus:
            self._check_password(request, body.password, "reauth")
            self.store.mark_reauth(request.state.session, self.clock())
            return AuthStatus(authenticated=True)

        return r
