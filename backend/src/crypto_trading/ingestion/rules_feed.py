"""Theo dõi bộ lọc sàn (ING-06, case 1-C15): đọc ``exchangeInfo`` mỗi giờ cho mọi môi trường dùng.

- Đổi so với bản đã lưu → ghi phiên bản mới + log cảnh báo nêu tên trường đổi.
- Cặp không còn ``TRADING`` / biến mất / thiếu loại lệnh cần / đọc hỏng → ``INVALID`` kèm mã lý do.
- Không đọc được quá ``STALE_AFTER`` → ``STALE``. Bộ lọc cũ vẫn trả ra để xem, **kèm trạng thái**;
  bên đặt lệnh (GĐ5, GĐ9) chỉ được dùng khi ``HEALTHY``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from crypto_trading.common.enums import BinanceEnv, SourceStatus
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.contracts.symbol_rules import (
    RulesError,
    SymbolRules,
    parse_rules,
    perpetual_ends,
)
from crypto_trading.storage.market_facts import RulesStore

log = logging.getLogger("crypto_trading.rules")

EVERY = timedelta(hours=1)
STALE_AFTER = timedelta(hours=2)
BASE_RETRY, MAX_RETRY = timedelta(minutes=1), timedelta(minutes=15)
TICK = 15.0


class InfoSource(Protocol):
    def exchange_info(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class RulesState:
    rules: SymbolRules | None = None
    known_since: datetime | None = None  # lúc bản đang dùng được ghi nhận
    checked_at: datetime | None = None  # lần đọc sàn thành công gần nhất
    error: str | None = None


@dataclass(frozen=True)
class RulesView:
    env: BinanceEnv
    symbol: str
    status: SourceStatus
    error: str | None
    checked_at: datetime | None
    known_since: datetime | None
    rules: SymbolRules | None


class RulesFeed:
    def __init__(self, sources: Mapping[BinanceEnv, InfoSource], store: RulesStore,
                 symbols: tuple[str, ...], *, clock: Clock = utcnow,
                 close: Callable[[], None] | None = None) -> None:
        self._sources, self._store, self._symbols = dict(sources), store, symbols
        self._clock, self._close = clock, close
        self._lock = threading.Lock()
        self._states = {(e, s): RulesState() for e in self._sources for s in symbols}
        self._next: dict[BinanceEnv, datetime] = {}
        #: Mọi hợp đồng vĩnh cửu trên sàn → giờ gỡ (``None`` = chưa có lịch), kèm lúc đọc.
        self._ends: dict[BinanceEnv, tuple[datetime, dict[str, datetime | None]]] = {}
        self._failures = dict.fromkeys(self._sources, 0)
        self._loaded = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # --- đọc ---------------------------------------------------------------------------------

    def views(self, symbol: str) -> list[RulesView]:
        now, out = self._clock(), []
        with self._lock:
            states = dict(self._states)
        for (env, s), st in states.items():
            if s != symbol:
                continue
            error = st.error or (st.rules.problem if st.rules is not None else None)
            if st.checked_at is None:
                status = SourceStatus.MISSING
            elif not timedelta(0) <= now - st.checked_at <= STALE_AFTER:
                status = SourceStatus.STALE
            else:
                status = SourceStatus.INVALID if error or st.rules is None \
                    else SourceStatus.HEALTHY
            out.append(RulesView(env, s, status, error, st.checked_at, st.known_since, st.rules))
        return out

    def ends_at(self, env: BinanceEnv, symbol: str) -> tuple[bool, datetime | None]:
        """(có biết không, giờ sàn gỡ cặp) của **mọi** hợp đồng vĩnh cửu, kể cả cặp bot không theo
        dõi giá: người dùng có thể đang giữ (MAN-04)."""
        with self._lock:
            read_at, ends = self._ends.get(env, (None, {}))
        if read_at is None or symbol not in ends \
                or not timedelta(0) <= self._clock() - read_at <= STALE_AFTER:
            return False, None
        return True, ends[symbol]

    # --- chạy ----------------------------------------------------------------------------------

    def _set(self, env: BinanceEnv, symbol: str, **kw: Any) -> None:
        with self._lock:
            self._states[env, symbol] = replace(self._states[env, symbol], **kw)

    def run_due(self) -> int:
        """Đọc các sàn đến hạn; trả số sàn đọc được. Không ném lỗi."""
        done = 0
        for env, source in self._sources.items():
            now = self._clock()
            if self._stop.is_set() or now < self._next.get(env, now):
                continue
            try:
                if not self._loaded:
                    for e, s in self._states:
                        if (old := self._store.last(e, s)) is not None:
                            self._set(e, s, rules=old[0], known_since=old[1])
                    self._loaded = True
                info = source.exchange_info()
                ends = perpetual_ends(info)
                with self._lock:
                    self._ends[env] = (now, ends)
                for symbol in self._symbols:
                    self._apply(env, symbol, info)
            except Exception as e:  # noqa: BLE001 — luồng nền không được chết
                self._failed(env, e)
                continue
            self._failures[env] = 0
            self._next[env] = now + EVERY
            done += 1
        return done

    def _apply(self, env: BinanceEnv, symbol: str, info: dict[str, Any]) -> None:
        now = self._clock()
        try:
            rules = parse_rules(info, symbol)
        except RulesError as e:
            log.error("bộ lọc sàn không dùng được",
                      extra={"env": env.value, "symbol": symbol, "error": str(e)})
            self._set(env, symbol, checked_at=now, error=str(e))
            return
        changed = self._store.save(env, rules, now)
        kw: dict[str, Any] = {"rules": rules, "checked_at": now, "error": None}
        if changed != []:
            kw["known_since"] = now
        self._set(env, symbol, **kw)
        if changed:
            log.warning("sàn đổi bộ lọc", extra={"env": env.value, "symbol": symbol,
                                                  "fields": ",".join(changed)})
        if rules.problem:
            log.error("cặp không giao dịch được", extra={"env": env.value, "symbol": symbol,
                                                          "error": rules.problem})

    def _failed(self, env: BinanceEnv, e: Exception) -> None:
        from binance_gateway.errors import GatewayError

        code = str(e) if isinstance(e, GatewayError) else type(e).__name__
        self._failures[env] += 1
        wait = min(BASE_RETRY * 2 ** min(self._failures[env] - 1, 10), MAX_RETRY)
        self._next[env] = self._clock() + wait
        log.warning("không đọc được bộ lọc sàn", extra={"env": env.value, "error": code,
                                                        "retry_s": wait.total_seconds()})

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_due()
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-rules", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._close is not None:
            self._close()
