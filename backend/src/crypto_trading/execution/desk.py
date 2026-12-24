"""Mọi lần đọc và gửi của phần đặt lệnh, trên cùng một sàn demo (EXE-03).

Số liệu lạ → ``BadData``, không đoán. Đồng hồ máy lệch quá 1 giây thì không vào lệnh mới, nhưng SL
và lệnh đóng **vẫn gửi được**: chữ ký dùng giờ của sàn (giờ máy cộng độ lệch đã đo), nên máy lệch
không phải lý do để bỏ mặc vị thế đang mở.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
from binance_gateway.client import HISTORY_SPAN_MS, MAX_HISTORY, BinanceReadClient
from binance_gateway.clock import DEFAULT_MAX_SKEW, ServerClock
from binance_gateway.errors import ClockNotSyncedError
from binance_gateway.ratelimit import RateGuard
from binance_orders.client import DEMO_HOST, TIMEOUT, DemoOrderClient
from binance_orders.errors import OutcomeUnknownError
from binance_orders.models import StopState, parse_stop

from crypto_trading.account import parse
from crypto_trading.account.parse import BadData, Fill
from crypto_trading.common.time import Clock
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.contracts.symbol_rules import SymbolRules, parse_rules

SYNC_EVERY = timedelta(minutes=1)


class DemoDesk:
    def __init__(self, keys: BinanceCredentials, *, guard: RateGuard, clock: Clock,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._keys, self._clock = (keys.api_key, keys.api_secret), clock
        self.clock = ServerClock(clock, max_skew=timedelta(hours=1))
        self.read = BinanceReadClient(f"https://{DEMO_HOST}", guard=guard, server_clock=self.clock,
                                      clock=clock, transport=transport, timeout=TIMEOUT)
        self.orders = DemoOrderClient(*self._keys, guard=guard, server_clock=self.clock,
                                      transport=transport)

    def close(self) -> None:
        self.read.close()
        self.orders.close()

    # --- giờ ------------------------------------------------------------------------------------

    def ready(self) -> None:
        """Số đo giờ phải mới. Không đo được → lỗi, chưa ký gì."""
        s = self.clock.sample
        if s is None or not timedelta(0) <= self._clock() - s.measured_at <= SYNC_EVERY:
            self.read.sync_time()
        if not self.clock.signing_allowed():
            raise ClockNotSyncedError(f"CLOCK_{self.clock.status()}")

    @property
    def clock_close(self) -> bool:
        """Giờ máy lệch với sàn không quá 1 giây."""
        s = self.clock.sample
        return s is not None and abs(s.offset_ms) <= DEFAULT_MAX_SKEW // timedelta(milliseconds=1)

    # --- đọc ------------------------------------------------------------------------------------

    def held(self) -> dict[str, Decimal]:
        """Mọi vị thế đang mở: dương là mua, âm là bán. Tài khoản hai chiều → lỗi."""
        out: dict[str, Decimal] = {}
        for r in parse.rows(self.read.positions(*self._keys), "positionRisk"):
            if (qty := parse.num(r, "positionAmt")) == 0:
                continue
            if r.get("positionSide", "BOTH") != "BOTH" or (s := _symbol(r)) in out:
                raise BadData("positionSide")
            out[s] = qty
        return out

    def stops(self, symbol: str) -> tuple[list[StopState], int]:
        """SL, TP đang chờ của một cặp, và số dòng không đọc được (loại lệnh khác)."""
        rows = parse.rows(self.read.open_algo_orders(symbol, *self._keys), "openAlgoOrders")
        got = [s for r in rows if (s := parse_stop(dict(r))) is not None and s.symbol == symbol]
        return got, len(rows) - len(got)

    def waiting_orders(self, symbol: str) -> int:
        """Mọi lệnh chờ của một cặp, kể cả SL."""
        return len(self.read.open_orders(symbol, *self._keys)) \
            + len(self.read.open_algo_orders(symbol, *self._keys))

    def fills(self, symbol: str, since_ms: int) -> list[Fill]:
        """Từng lần khớp từ ``since_ms`` tới giờ, cũ → mới."""
        out: dict[int, Fill] = {}
        now, lo = self.clock.timestamp_ms(), since_ms
        while lo <= now:
            hi = min(lo + HISTORY_SPAN_MS, now)
            rows = parse.rows(self.read.user_trades(symbol, *self._keys, start_ms=lo, end_ms=hi),
                              "userTrades")
            if len(rows) >= MAX_HISTORY:
                raise BadData("userTrades")
            out |= {f.fill_id: f for r in rows if (f := parse.fill(r, symbol))}
            lo = hi + 1
        return [out[k] for k in sorted(out)]

    def mark(self, symbol: str) -> Decimal:
        price = parse.num(self.read.premium_index(symbol), "markPrice")
        if price <= 0:
            raise BadData("markPrice")
        return price

    def rules(self, symbol: str) -> SymbolRules:
        return parse_rules(self.read.exchange_info(), symbol)

    def one_way(self) -> bool:
        """Một chiều (DEC-37) và chỉ ký quỹ bằng USDT."""
        c = self.read.account_config(*self._keys)
        return c.get("dualSidePosition") is False and c.get("multiAssetsMargin") is False

    # --- cài đặt cặp ----------------------------------------------------------------------------

    def set_up(self, symbol: str, leverage: int) -> bool:
        """Đặt isolated và đòn bẩy; ``True`` chỉ khi **đọc lại** thấy đúng."""
        for action in (lambda: self.orders.set_isolated(symbol),
                       lambda: self.orders.set_leverage(symbol, leverage)):
            try:
                action()
            except OutcomeUnknownError:
                pass
        rows = parse.rows(self.read.symbol_config(symbol, *self._keys), "symbolConfig")
        return [(r.get("symbol"), r.get("marginType"), r.get("leverage")) for r in rows] \
            == [(symbol, "ISOLATED", leverage)]


def _symbol(r: Mapping[str, Any]) -> str:
    if not isinstance(s := r.get("symbol"), str) or not s:
        raise BadData("symbol")
    return s
