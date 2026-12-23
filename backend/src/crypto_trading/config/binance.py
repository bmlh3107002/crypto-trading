"""Môi trường Binance (SEC-05, DEC-08) và khóa API (SEC-03, DEC-09).

- ``CT_BINANCE_ENV`` **bắt buộc**, đúng ``TESTNET`` hoặc ``MAINNET`` (không nhận ``testnet``,
  khoảng trắng, giá trị khác). Thiếu / sai → ``ConfigError`` → backend không khởi động (0-C06).
  Mặc định TESTNET nằm ở ``.env.example``, không nằm trong code: không có đường "quên cấu hình"
  nào dẫn tới một môi trường cụ thể.
- Base URL **cố định trong code** theo môi trường; không có biến môi trường nào đổi được URL.
- Khóa API chỉ đọc từ biến môi trường (``.env`` → compose); giữ trong ``Secret``.

Nguồn URL (đọc 2026-12-15, trang chính thức developers.binance.com):
- ``docs/derivatives/usds-margined-futures/general-info``: REST ``https://fapi.binance.com``;
  testnet REST ``https://demo-fapi.binance.com``, testnet WebSocket ``wss://demo-fstream.binance.com``.
- ``docs/derivatives/usds-margined-futures/websocket-market-streams``: ``wss://fstream.binance.com``
  (trang này còn liệt kê ``wss://stream.binancefuture.com`` không ghi là môi trường nào, và đường
  dẫn ``/public/ws/...`` — **chưa thống nhất**, kiểm lại khi làm WebSocket ở GĐ1).
- ``docs/wallet/account/api-key-permission``: ``GET /sapi/v1/account/apiRestrictions`` trên
  ``https://api.binance.com``; trang **không nói** testnet có endpoint này → TESTNET coi là
  không có (``sapi_base = None``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.secrets import Secret
from crypto_trading.ops.logging import register_secret

ENV_VAR = "CT_BINANCE_ENV"
KEY_VAR = "CT_BINANCE_API_KEY"
SECRET_VAR = "CT_BINANCE_API_SECRET"


class ConfigError(RuntimeError):
    """Cấu hình sai → không khởi động. Thông điệp không bao giờ chứa giá trị bí mật."""


@dataclass(frozen=True)
class BinanceEndpoints:
    env: BinanceEnv
    futures_rest: str
    futures_ws: str
    #: Host chứa ``/sapi`` (kiểm quyền khóa). ``None`` = môi trường không có (TESTNET).
    sapi_rest: str | None


ENDPOINTS: Mapping[BinanceEnv, BinanceEndpoints] = MappingProxyType({
    BinanceEnv.TESTNET: BinanceEndpoints(
        env=BinanceEnv.TESTNET,
        futures_rest="https://demo-fapi.binance.com",
        futures_ws="wss://demo-fstream.binance.com",
        sapi_rest=None,
    ),
    BinanceEnv.MAINNET: BinanceEndpoints(
        env=BinanceEnv.MAINNET,
        futures_rest="https://fapi.binance.com",
        futures_ws="wss://fstream.binance.com",
        sapi_rest="https://api.binance.com",
    ),
})


def load_binance_env(env: Mapping[str, str]) -> BinanceEnv:
    raw = env.get(ENV_VAR)
    if raw is None or raw == "":
        raise ConfigError(f"Thiếu {ENV_VAR} (TESTNET hoặc MAINNET)")
    try:
        return BinanceEnv(raw)
    except ValueError:
        # Giá trị môi trường không phải bí mật, nhưng vẫn chỉ in dạng an toàn (cắt + repr).
        raise ConfigError(
            f"{ENV_VAR} phải đúng TESTNET hoặc MAINNET (chữ hoa, không khoảng trắng); "
            f"nhận {raw[:16]!r}"
        ) from None


def endpoints_for(env: BinanceEnv) -> BinanceEndpoints:
    return ENDPOINTS[BinanceEnv(env)]


@dataclass(frozen=True)
class BinanceCredentials:
    api_key: Secret
    api_secret: Secret

    def __repr__(self) -> str:
        return "BinanceCredentials(***, ***)"


# Không ép định dạng chính xác của Binance (đoán sai thì chặn nhầm khóa đúng); chỉ chặn chắc chắn
# sai: khoảng trắng, dấu nháy, ký tự lạ, quá ngắn / quá dài.
KEY_SHAPE = re.compile(r"^[A-Za-z0-9]{32,128}$")


def load_credentials(env: Mapping[str, str]) -> BinanceCredentials:
    """Đọc khóa từ biến môi trường. Thiếu / sai định dạng → ``ConfigError`` chỉ nêu **tên biến**,
    không bao giờ nêu giá trị, độ dài hay ký tự nào của khóa."""
    values: dict[str, str] = {}
    for var in (KEY_VAR, SECRET_VAR):
        raw = env.get(var) or ""
        if len(raw) >= 8:
            register_secret(raw)  # khóa thật dán thừa ký tự vẫn phải được che
        if not raw:
            raise ConfigError(f"Thiếu {var}")
        if not KEY_SHAPE.fullmatch(raw):
            raise ConfigError(
                f"{var} sai định dạng (chỉ chữ và số, không khoảng trắng / dấu nháy)"
            )
        values[var] = raw
    if values[KEY_VAR] == values[SECRET_VAR]:
        raise ConfigError(f"{KEY_VAR} và {SECRET_VAR} trùng nhau — dán nhầm?")
    return BinanceCredentials(
        api_key=Secret("binance_api_key", values[KEY_VAR]),
        api_secret=Secret("binance_api_secret", values[SECRET_VAR]),
    )
