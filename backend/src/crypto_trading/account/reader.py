"""Đọc trọn vẹn tài khoản một lần (MAN-03): đủ hết hoặc báo lỗi, không trả số liệu dở dang."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from binance_gateway.client import READ_ONLY_PATHS, BinanceReadClient

from crypto_trading.account import parse
from crypto_trading.account.parse import BadData
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.contracts.account import AccountSnapshot

#: Nhiều hơn thì một lần đọc tốn quá nhiều lượt, số liệu không kịp mới.
MAX_SYMBOLS = 30
RETRY_PAUSE = 1.0


class Mismatch(RuntimeError):
    """Hai đường đọc nói khác nhau về vị thế đang mở, cả khi đã đọc lại."""


class TooManyPositions(RuntimeError):
    pass


def weight(symbols: int) -> int:
    """Số lượt một lần đọc thường dùng."""
    w = READ_ONLY_PATHS
    return (w["/fapi/v3/account"] + w["/fapi/v3/positionRisk"] + w["/fapi/v1/accountConfig"]
            + symbols * (w["/fapi/v1/symbolConfig"] + w["/fapi/v1/openOrders"]
                         + w["/fapi/v1/openAlgoOrders"]))


class AccountReader:
    def __init__(self, client: BinanceReadClient, credentials: BinanceCredentials,
                 env: BinanceEnv, *, clock: Clock = utcnow,
                 pause: Callable[[float], object] = time.sleep) -> None:
        self._client, self._env, self._clock, self._pause = client, env, clock, pause
        self._keys = (credentials.api_key, credentials.api_secret)

    def read(self) -> AccountSnapshot:
        """Lỗi mạng / khóa → ``GatewayError``; số liệu lạ → ``BadData``."""
        config = self._client.account_config(*self._keys)
        hedge = parse.flag(config, "dualSidePosition")
        multi = parse.flag(config, "multiAssetsMargin")
        at = self._clock()
        account, found = self._agreed()
        if found is None:  # lệnh vừa khớp giữa hai lần gọi thì lần sau sẽ khớp nhau
            self._pause(RETRY_PAUSE)
            at = self._clock()
            account, found = self._agreed()
            if found is None:
                raise Mismatch
        symbols = sorted({r["symbol"] for r in found})
        if len(symbols) > MAX_SYMBOLS:
            raise TooManyPositions
        orders = {s: (self._client.symbol_config(s, *self._keys),
                      self._client.open_orders(s, *self._keys),
                      self._client.open_algo_orders(s, *self._keys)) for s in symbols}
        money = parse.balances(account)
        return AccountSnapshot(
            env=self._env, read_at=at, wallet=money.wallet, available=money.available,
            unrealized=money.unrealized, other_assets=money.others, hedge_mode=hedge,
            multi_assets=multi,
            positions=tuple(parse.position(r, *orders[r["symbol"]]) for r in found))

    def _agreed(self) -> tuple[dict[str, Any], list[Any] | None]:
        """Số dư và các vị thế đang mở; ``None`` = hai đường đọc không khớp."""
        account = self._client.account(*self._keys)
        risk = self._client.positions(*self._keys)
        amounts = parse.open_amounts(risk)
        # Danh sách rỗng mà tổng ký quỹ khác 0 → danh sách sai. Chiều ngược lại không xét: số tổng
        # chỉ tính USDT, vị thế USDC có thể có tổng bằng 0.
        used = parse.num(account, "totalPositionInitialMargin") != 0
        if amounts != parse.open_amounts(account.get("positions")) or (used and not amounts):
            return account, None
        return account, [r for r in risk if parse.num(r, "positionAmt") != 0]


__all__ = ["AccountReader", "BadData", "Mismatch", "TooManyPositions", "weight"]
