"""Khóa giao dịch trên sàn demo (EXE-02, DEC-79).

Biến riêng và **không có biến chọn môi trường**: phần gửi lệnh chỉ biết sàn demo. Khóa trùng với
khóa sàn thật thì bị từ chối để khóa đó không bị gửi nhầm sang sàn demo. Không bao giờ nhắc lại giá
trị.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum, unique

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.secrets import Secret
from crypto_trading.config import account, binance
from crypto_trading.config.binance import KEY_SHAPE, BinanceCredentials
from crypto_trading.ops.logging import register_secret

KEY_VAR = "CT_DEMO_TRADE_API_KEY"
SECRET_VAR = "CT_DEMO_TRADE_API_SECRET"


@unique
class DemoTradeSetup(StrEnum):
    NO_KEY = "NO_KEY"
    NO_SECRET = "NO_SECRET"
    BAD_KEY = "BAD_KEY"
    BAD_SECRET = "BAD_SECRET"
    SAME_VALUES = "SAME_VALUES"
    REAL_KEY = "REAL_KEY"  # trùng khóa đang dùng cho sàn thật


def load_demo_trade(env: Mapping[str, str]) -> BinanceCredentials | DemoTradeSetup:
    def read(var: str) -> str:
        raw = (env.get(var) or "").strip()
        if len(raw) >= 8:
            register_secret(raw)
        return raw

    S = DemoTradeSetup
    key, secret = read(KEY_VAR), read(SECRET_VAR)
    # Không ghi rõ TESTNET thì coi là khóa sàn thật.
    real = {read(k) for k, e in ((binance.KEY_VAR, binance.ENV_VAR),
                                 (account.KEY_VAR, account.ENV_VAR))
            if (env.get(e) or "").strip() != BinanceEnv.TESTNET.value}
    for bad, setup in (
        (not key, S.NO_KEY),
        (KEY_SHAPE.fullmatch(key) is None, S.BAD_KEY),
        (not secret, S.NO_SECRET),
        (KEY_SHAPE.fullmatch(secret) is None, S.BAD_SECRET),
        (key == secret, S.SAME_VALUES),
        (key in real, S.REAL_KEY),
    ):
        if bad:
            return setup
    return BinanceCredentials(Secret("demo_trade_api_key", key),
                              Secret("demo_trade_api_secret", secret))
