"""Đọc từng lần khớp và SL đã chạm để nhìn lại lệnh tự đánh (MAN-06). Chỉ chạy khi có DB.

Không đoán lúc nào có lệnh mới: sổ lãi lỗ đã cất (``account_income``) nói rõ lần khớp nào tồn tại, ở
đây chỉ đi lấp chỗ còn thiếu, cũ trước. Tắt máy nhiều ngày thì bật lại tự lấp tiếp.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from binance_gateway.client import MAX_HISTORY, READ_ONLY_PATHS, BinanceReadClient

from crypto_trading.account import parse
from crypto_trading.account.income import KEEP, account_id
from crypto_trading.account.ledger import USDT
from crypto_trading.account.parse import BadData, Fill, StopHit
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.common.time import Clock, floor_epoch_ms
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.contracts.account import AccountSnapshot
from crypto_trading.risk.budget import day_start
from crypto_trading.storage.account_trades import Gap, TradeStore

log = logging.getLogger("crypto_trading.account")

#: Nhịp tìm chỗ thiếu (chỉ hỏi DB). Còn chỗ thiếu thì nhịp sau làm tiếp ngay.
EVERY = timedelta(minutes=1)
#: Hỏi rồi mà sàn vẫn chưa trả thì đợi chừng này mới hỏi lại đúng chỗ đó.
AGAIN = timedelta(hours=1)
#: Vừa khớp xong thì đợi chừng này: SL vừa chạm có thể chưa kịp mang mã lệnh thật.
SETTLE = timedelta(seconds=15)
#: Mỗi nhịp hỏi tối đa chừng này khoảng, để không làm chậm phần canh SL.
WINDOWS, PAGES = 2, 3
#: Một khoảng, và phần hỏi lùi lại trước chỗ thiếu: lần khớp không mất phí thì sổ lãi lỗ không có
#: dòng nào, và SL dạng lệnh giới hạn có thể chạm trước, khớp sau. Cộng lại vừa đúng 7 ngày, mức
#: sàn cho hỏi một lần.
SPAN, LEAD = timedelta(days=6), timedelta(days=1)
#: Giá để quy phí bằng đồng khác ra USDT.
PRICES_EVERY = timedelta(hours=1)


@dataclass(frozen=True)
class FillState:
    at: datetime
    #: Các cặp đang giữ khối lượng khác với các lần khớp đã có.
    odd: tuple[str, ...]
    #: Còn chỗ thiếu đang hỏi tiếp. ``False`` không có nghĩa là đủ: sàn có thể đã không trả.
    busy: bool = False
    prices: Mapping[str, Decimal] = field(default_factory=dict)


class FillFeed:
    def __init__(self, client: BinanceReadClient, credentials: BinanceCredentials, env: BinanceEnv,
                 store: TradeStore, *, clock: Clock) -> None:
        self._client, self._env, self._store, self._clock = client, env, store, clock
        self._keys = (credentials.api_key, credentials.api_secret)
        self._account = account_id(credentials)
        self._next: datetime | None = None
        self._seen: datetime | None = None
        #: Chỗ thiếu hoặc cặp lệch đã hỏi mà không ra → lúc được hỏi lại.
        self._later: dict[Gap | str, datetime] = {}
        self._odd: set[str] = set()
        self._prices: dict[str, Decimal] = {}
        self._prices_next: datetime | None = None
        self._used = 0
        self._error: str | None = None
        self.state: FillState | None = None

    def update(self, a: AccountSnapshot, saved_at: datetime | None) -> int:
        """``saved_at``: lần cuối sổ lãi lỗ được cất, vừa đổi thì tìm chỗ thiếu ngay. Trả số lượt
        đã dùng. Không ném lỗi: phần này hỏng không được đụng tới phần canh lệnh."""
        self._used, now = 0, self._clock()
        if self._seen == saved_at and self._next is not None \
                and timedelta(0) < self._next - now <= EVERY:
            return 0
        self._seen = saved_at
        self._next = now + EVERY
        try:
            if self._fill(a, now):
                self._next = None
        except Exception as e:  # noqa: BLE001
            if self._error != (name := type(e).__name__):
                log.warning("chưa đọc được từng lần khớp", extra={
                    "error_type": name, "detail": getattr(e, "code", None)})
            self._error = name
        else:
            self._error = None
        return self._used

    def _fill(self, a: AccountSnapshot, now: datetime) -> bool:
        """``True``: còn chỗ thiếu nên hỏi tiếp ngay nhịp sau."""
        since = day_start(now - KEEP)
        self._later = {k: t for k, t in self._later.items() if now < t <= now + AGAIN}
        gaps = self._store.gaps(self._env, self._account, since)
        for _ in range(WINDOWS):
            todo = next((g for g in gaps if g not in self._later and g.at <= now - SETTLE), None)
            if todo is None:
                break
            # Một ngày quá nhiều lần khớp thì đọc tiếp từ chỗ đã có, không đọc lại từ đầu.
            have = self._store.last_fill(self._env, self._account, todo.symbol, todo.at)
            done = self._window(todo.symbol, max(todo.at - LEAD, have or since), now)
            gaps = self._store.gaps(self._env, self._account, since)
            self._later |= {g: now + AGAIN for g in gaps if g == todo or (
                g.symbol == todo.symbol and todo.at <= g.at < done)}
        odd: set[str] = set()
        if not gaps:
            # Lần khớp không mất phí thì sổ lãi lỗ không có dòng nào: chỉ thấy ở khối lượng.
            odd = self._differs(a)
            for symbol in sorted(s for s in odd if s in self._odd and s not in self._later
                                 )[:WINDOWS]:
                self._later[symbol] = now + AGAIN
                self._window(symbol, now - SPAN, now)
        # Lệnh vừa khớp giữa hai lần đọc cũng lệch một nhịp: hai nhịp liền mới coi là lệch.
        shown, self._odd = odd & self._odd, odd
        self._read_prices(since, now)
        busy = any(g not in self._later for g in gaps)
        self.state = FillState(now, tuple(sorted(shown)), busy, dict(self._prices))
        return busy

    def _differs(self, a: AccountSnapshot) -> set[str]:
        have: dict[tuple[str, Side], Decimal] = {}
        for (symbol, where), qty in self._store.net(self._env, self._account).items():
            if qty != 0:
                side = Side(where) if where != "BOTH" else Side.LONG if qty > 0 else Side.SHORT
                have[symbol, side] = abs(qty)
        held = {(p.symbol, p.side): p.qty for p in a.positions}
        return {k[0] for k in have.keys() | held.keys() if have.get(k) != held.get(k)}

    # --- đọc sàn -----------------------------------------------------------------------------

    def _window(self, symbol: str, start: datetime, now: datetime) -> datetime:
        """Lần khớp và SL đã chạm của một cặp từ ``start``, cất cùng lúc. Trả mốc đã đọc đủ tới."""
        end = min(start + SPAN, now)
        lo, hi = floor_epoch_ms(start), floor_epoch_ms(end)
        fills: dict[int, Fill] = {}
        at, done = lo, end
        for n in range(PAGES):  # cũ → mới
            page = [parse.fill(r, symbol) for r in self._ask(
                self._client.user_trades, "/fapi/v1/userTrades", symbol, at, hi)]
            fills |= {f.fill_id: f for f in page}
            if len(page) < MAX_HISTORY:
                break
            last = max(f.at for f in page)
            if n == PAGES - 1 or floor_epoch_ms(last) <= at:
                done = last  # còn nữa: nhịp sau thấy vẫn thiếu mà hỏi tiếp từ đây
                break
            at = floor_epoch_ms(last)
        stops: dict[int, StopHit] = {}
        first = lo - int(LEAD.total_seconds() * 1000)
        for _ in range(PAGES):  # mới → cũ
            raw = self._ask(self._client.all_algo_orders, "/fapi/v1/allAlgoOrders", symbol, first,
                            hi)
            stops |= {h.algo_id: h for r in raw if (h := parse.stop_hit(r, symbol)) is not None}
            if len(raw) < MAX_HISTORY or not first < (old := parse.changed_ms(raw[-1])) < hi:
                break
            hi = old
        self._store.add(self._env, self._account, list(fills.values()), list(stops.values()))
        return done

    def _ask(self, call: Callable[..., list[Any]], path: str, symbol: str, lo: int,
             hi: int) -> list[Mapping[str, Any]]:
        self._used += READ_ONLY_PATHS[path]
        return parse.rows(call(symbol, *self._keys, start_ms=lo, end_ms=hi), path.rsplit("/", 1)[1])

    def _read_prices(self, since: datetime, now: datetime) -> None:
        """Phí trả bằng BNB… quy theo giá **bây giờ**. Hỏi không được thì giữ giá cũ."""
        assets = self._store.assets(self._env, self._account, since) - {USDT}
        due = self._prices_next is None or not timedelta(0) < self._prices_next - now \
            <= PRICES_EVERY
        ask = assets if due else assets - self._prices.keys()
        if due:
            self._prices_next = now + PRICES_EVERY
        for asset in sorted(ask):
            self._used += READ_ONLY_PATHS["/fapi/v1/premiumIndex"]
            try:
                got = self._client.premium_index(asset + USDT)
                if got.get("symbol") != asset + USDT or (price := parse.num(got, "markPrice")) <= 0:
                    raise BadData("markPrice")
                self._prices[asset] = price
            except Exception as e:  # noqa: BLE001
                log.warning("chưa hỏi được giá để quy đổi phí",
                            extra={"error_type": type(e).__name__})
                return
