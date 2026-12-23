"""Khóa riêng chỉ để xem tài khoản người dùng (MAN-03, DEC-74).

Tách hẳn khỏi khóa của phần tự động: biến riêng, môi trường riêng, không đổi ``CT_BINANCE_ENV``.
Thiếu hoặc sai **không** làm backend dừng, chỉ phần xem tài khoản không chạy. Không bao giờ ném lỗi,
không bao giờ nhắc lại giá trị đã đọc.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum, unique

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.secrets import Secret
from crypto_trading.config.binance import KEY_SHAPE, BinanceCredentials
from crypto_trading.config.binance import KEY_VAR as BOT_KEY_VAR
from crypto_trading.ops.logging import register_secret

ENV_VAR = "CT_ACCOUNT_ENV"
KEY_VAR = "CT_ACCOUNT_API_KEY"
SECRET_VAR = "CT_ACCOUNT_API_SECRET"


@unique
class AccountSetup(StrEnum):
    OFF = "OFF"  # chưa điền gì
    NO_ENV = "NO_ENV"
    BAD_ENV = "BAD_ENV"
    NO_KEY = "NO_KEY"
    NO_SECRET = "NO_SECRET"
    BAD_KEY = "BAD_KEY"
    BAD_SECRET = "BAD_SECRET"
    SAME_VALUES = "SAME_VALUES"  # khóa và secret trùng nhau: dán nhầm
    SAME_AS_BOT = "SAME_AS_BOT"  # trùng khóa của phần tự động: khóa đó đặt được lệnh
    READY = "READY"


@dataclass(frozen=True)
class AccountConfig:
    """Chỉ ``READY`` mới có đủ ``env`` và ``credentials``."""
    setup: AccountSetup
    env: BinanceEnv | None = None
    credentials: BinanceCredentials | None = None


def _read(env: Mapping[str, str], var: str) -> str:
    raw = (env.get(var) or "").strip()
    if len(raw) >= 8:
        register_secret(raw)  # sai định dạng vẫn có thể là khóa thật dán lẫn ký tự thừa
    return raw


def load_account(env: Mapping[str, str]) -> AccountConfig:
    S = AccountSetup
    key, secret = _read(env, KEY_VAR), _read(env, SECRET_VAR)
    name = (env.get(ENV_VAR) or "").strip()
    if not key and not secret and not name:
        return AccountConfig(S.OFF)
    for bad, setup in (
        (not name, S.NO_ENV),
        (name not in BinanceEnv.__members__, S.BAD_ENV),
        (not key, S.NO_KEY),
        (KEY_SHAPE.fullmatch(key) is None, S.BAD_KEY),
        (not secret, S.NO_SECRET),
        (KEY_SHAPE.fullmatch(secret) is None, S.BAD_SECRET),
        (key == secret, S.SAME_VALUES),
        (key == (env.get(BOT_KEY_VAR) or "").strip(), S.SAME_AS_BOT),
    ):
        if bad:
            return AccountConfig(setup)
    return AccountConfig(S.READY, BinanceEnv(name), BinanceCredentials(
        Secret("account_api_key", key), Secret("account_api_secret", secret)))
