"""Bàn thử bot tự đánh (EXE-04 … 06): sàn demo giả, sổ thật, Safety thật, cổng duyệt thật."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from binance_gateway.ratelimit import RateGuard

from crypto_trading.common.enums import SafetyState, Side, SourceStatus, Timeframe, TradingMode
from crypto_trading.contracts.candle import DELTAS
from crypto_trading.contracts.demo_profile import DemoProfile, DemoSettings
from crypto_trading.execution.bot import DemoBot
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.ingestion.candle_feed import MARKET_ENV
from crypto_trading.ingestion.candles import Series
from crypto_trading.ingestion.live import Quote
from crypto_trading.orchestrator.approver import ApprovalSources, Approver
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.strategy import breakout
from tests.demo_exchange import DemoExchange
from tests.keeper_rig import KEYS, ORDER
from tests.test_approval import offer, result, view
from tests.test_market_facts import TEST, rules

D = Decimal
BTC, ETH = "BTCUSDT", "ETHUSDT"
H4 = timedelta(hours=4)
#: Nến tín hiệu đóng lúc này; ``DemoExchange`` bắt đầu lúc 09:00.
BAR = datetime.fromisoformat("2026-12-24T12:00:00+00:00")


class BotRig:
    def __init__(self, repo: SqlRepository, ex: DemoExchange | None = None) -> None:
        self.repo, self.ex = repo, ex or DemoExchange()
        self.allow: Callable[[str], bool] = lambda symbol: True
        self.results: list[Any] = []
        #: Luật tới lượt. Lịch thật (``rotation.turn``) thử ở ``test_rotation_bot.py``.
        self.turn: Callable[[datetime], str] = lambda at: breakout.STRATEGY
        self.boot()
        self.resume()

    def boot(self) -> DemoBot:
        ex = self.ex
        self.desk = DemoDesk(KEYS, guard=RateGuard(ex.clock), clock=ex.clock,
                             transport=httpx.MockTransport(ex))
        self.safety = SafetySupervisor(self.repo, "test", clock=ex.clock,
                                       loss_lock=lambda: self.bot.ledger.loss_lock())
        self.bot = DemoBot(self.repo, self.desk, clock=ex.clock, safety=lambda: self.safety.state,
                           may_open=lambda s: self.safety.state is SafetyState.ACTIVE
                           and self.allow(s), mono=ex.mono, pause=ex.pause)
        self.approver = Approver(self.repo, self.bot.ledger, ApprovalSources(
            results=lambda name, at: [r for r in self.results if r.strategy == name],
            view=lambda s, at: view(s, at=at, until=at + H4), blocks=lambda: [],
            safety=lambda: self.safety.state, mode=lambda: TradingMode.PAPER,
            clock_ok=lambda: True, quote=self.quote, profile=self.bot.profile,
            rules=lambda s: rules(TEST, s), drilling=self.bot.drilling), clock=ex.clock,
            executor=True, demo=True, turn=lambda at: self.turn(at))
        return self.bot

    def quote(self, s: str) -> tuple[Quote, SourceStatus]:
        p = self.ex.price[s]
        return Quote(self.ex.clock(), p, p), SourceStatus.HEALTHY

    def resume(self) -> None:
        self.safety.resume("USER_RESUME", trigger_source="dashboard", actor="user")

    def save(self, capital: Any = 100, risk: Any = 15, leverage: int = 50, day: Any = 15,
             week: Any = 15) -> DemoProfile:
        last = self.bot.profile()
        return self.bot.profiles.save(DemoSettings(
            paper_capital=capital, risk_percent=risk, max_leverage=leverage,
            daily_loss_percent=day, weekly_loss_percent=week),
            after=last.version if last else 0, at=self.ex.clock(), actor="user")

    def signal(self, bar: datetime = BAR, side: Side = Side.LONG, symbol: str = ETH,
               rule: str = breakout.STRATEGY) -> str:
        """Tín hiệu của ``rule`` ở nến đóng lúc ``bar``, giá vào quanh 1.546, SL 1.463,16."""
        self.ex.t = (bar - self.ex.clock()).total_seconds() + self.ex.t + 40
        self.ex.price[symbol] = D("1546.22") if symbol == ETH else D("47230.1")
        p = offer(symbol, side, bar=bar, strategy=rule)
        other = BTC if symbol == ETH else ETH
        self.results = [result(other, bar=bar, strategy=rule),
                        result(symbol, p, bar=bar, strategy=rule)]
        return p.proposal_id

    def candles(self, *lows: str, first: datetime = BAR - 9 * H4, symbol: str = ETH) -> None:
        """Nến H4 của sàn thật, mỗi nến một đáy; nến đầu đóng lúc ``first``."""
        step, raw = DELTAS[Timeframe.H4], []
        for i, low in enumerate(lows):
            opened = int((first + (i - 1) * step).timestamp() * 1000)
            lo = D(low)
            raw.append([opened, str(lo + 5), str(lo + 9), low, str(lo + 5), "9",
                        opened + 4 * 3_600_000 - 1, "9", 9, "1", "1", "0"])
        CandleStore(self.repo).ingest(Series(MARKET_ENV, symbol, Timeframe.H4), raw,
                                      server_time=self.ex.clock(), ingested_at=self.ex.clock(),
                                      backfill=False)

    def beat(self) -> float:
        """Một nhịp của luồng thật."""
        wait = self.bot.keeper.keep()
        self.bot.auto.step()
        if self.bot.keeper._wake.is_set():
            self.bot.keeper._wake.clear()
            return 0.0
        return wait

    def run(self, seconds: float, *, approve: bool = False) -> None:
        end = self.ex.t + seconds
        while self.ex.t < end:
            if approve:
                self.approver.run_once()
            self.ex.pause(self.beat())

    # --- nhìn lại -------------------------------------------------------------------------------

    @property
    def entries(self) -> list[dict[str, str]]:
        return [p for p in self.ex.sent(*ORDER) if p["reduceOnly"] == "false"]

    @property
    def held(self) -> dict[str, Decimal]:
        return {s: q for s, q in self.ex.amt.items() if q}

    @property
    def closed(self) -> Any:
        """Dòng đóng lệnh gần nhất trong sổ lệnh."""
        return self.bot.store.history()[-1][-1]

    @property
    def book(self) -> list[Any]:
        return self.bot.ledger.events()
