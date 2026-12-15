"""Cấu hình đăng nhập Dashboard (SEC-01, SEC-02).

Nguồn: gold_trading@72b7dd2 ``auth/config.py`` (kiểm ``GT_PUBLIC_URL``: chỉ scheme://host[:port];
http chỉ cho localhost). Bỏ toàn bộ phần Keycloak (DEC-07).

Biến môi trường:
- ``CT_PUBLIC_URL`` (bắt buộc): địa chỉ người dùng mở Dashboard, vd. ``https://may.tailnet.ts.net``
  hoặc ``http://localhost:8090``. Dùng làm Origin hợp lệ duy nhất và Host được phép.
- ``CT_DASHBOARD_PASSWORD_HASH`` (bắt buộc): chuỗi băm từ ``ct-hash-password``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlsplit

from crypto_trading.config.binance import ConfigError
from crypto_trading.ops.logging import register_secret
from crypto_trading.security.password import PasswordHashError, ScryptHash, parse_hash

PUBLIC_URL_VAR = "CT_PUBLIC_URL"
PASSWORD_HASH_VAR = "CT_DASHBOARD_PASSWORD_HASH"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})


@dataclass(frozen=True)
class AuthConfig:
    public_url: str
    password_hash: ScryptHash = field(repr=False)
    session_idle: timedelta = timedelta(minutes=30)
    session_max: timedelta = timedelta(hours=8)
    #: Nhập lại mật khẩu có hiệu lực trong khoảng này, dùng **một lần** (bật LIVE, mở HALTED...).
    reauth_window: timedelta = timedelta(minutes=5)
    #: Sai liên tiếp ``lockout_after`` lần → khóa ``lockout_base``, nhân đôi mỗi lần,
    #: trần ``lockout_max``.
    lockout_after: int = 5
    lockout_base: timedelta = timedelta(minutes=1)
    lockout_max: timedelta = timedelta(hours=1)

    @property
    def origin(self) -> str:
        return self.public_url

    @property
    def public_host(self) -> str:
        return urlsplit(self.public_url).hostname or ""

    @property
    def allowed_hosts(self) -> list[str]:
        return sorted({self.public_host, "localhost", "127.0.0.1", "backend"})

    @property
    def cookie_secure(self) -> bool:
        return True  # cookie ``__Host-`` bắt buộc Secure; localhost được trình duyệt coi là an toàn


def check_public_url(raw: str | None) -> str:
    if not raw:
        raise ConfigError(f"Thiếu {PUBLIC_URL_VAR}")
    url = raw.rstrip("/")
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.path or p.query or p.fragment \
            or p.username or p.password:
        raise ConfigError(f"{PUBLIC_URL_VAR} chỉ gồm scheme://host[:port]")
    if p.scheme == "http" and p.hostname not in _LOCAL_HOSTS:
        raise ConfigError(
            f"{PUBLIC_URL_VAR} dùng http chỉ được cho localhost; máy khác phải qua HTTPS "
            "(Tailscale Serve)")
    return url


def load_auth_config(env: Mapping[str, str]) -> AuthConfig:
    public_url = check_public_url(env.get(PUBLIC_URL_VAR))
    raw = env.get(PASSWORD_HASH_VAR) or ""
    if not raw:
        raise ConfigError(f"Thiếu {PASSWORD_HASH_VAR} (sinh bằng: ct-hash-password)")
    if len(raw) >= 8:
        register_secret(raw)
    try:
        h = parse_hash(raw)
    except PasswordHashError as e:
        raise ConfigError(f"{PASSWORD_HASH_VAR} không hợp lệ: {e}") from None
    return AuthConfig(public_url=public_url, password_hash=h)
