"""Ghép phần tự đánh trên sàn demo lại thành một khối cho app (EXE-04 … 06).

``build`` chỉ được gọi khi môi trường là TESTNET và có khóa giao dịch của sàn demo. Không có thì app
vẫn chạy đủ mọi phần khác, chỉ là không có bot tự đánh.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.common.time import Clock
from crypto_trading.config.demo_trade import DemoTradeSetup
from crypto_trading.contracts.candle import Candle
from crypto_trading.contracts.demo_bot import (
    BotSetup,
    BotTrade,
    BotView,
    OpenTrade,
    RuleResult,
    Turn,
)
from crypto_trading.contracts.execution import Step, TradeEvent
from crypto_trading.contracts.pnl_day import PnlDay
from crypto_trading.execution.auto import Auto, net
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.execution.keeper import Keeper
from crypto_trading.execution.trade import Trade
from crypto_trading.ingestion.candle_feed import MARKET_ENV
from crypto_trading.ingestion.candles import Series
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.execution import ExecutionStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.storage.risk_profile import DEMO, RiskProfileStore
from crypto_trading.strategy import breakout, drill, reversal, rotation

SHOWN = 100
SETUPS = {DemoTradeSetup.NO_KEY: BotSetup.NO_KEY, DemoTradeSetup.REAL_KEY: BotSetup.REAL_KEY}


def setup_of(env: BinanceEnv, keys: object) -> BotSetup:
    if env is not BinanceEnv.TESTNET:
        return BotSetup.NOT_TESTNET
    if isinstance(keys, DemoTradeSetup):
        return SETUPS.get(keys, BotSetup.BAD_KEY)
    return BotSetup.READY


def summary(events: Sequence[TradeEvent]) -> BotTrade:
    """Một lệnh gộp từ các việc của nó."""
    t, first, last = Trade.replay(list(events)), events[0], events[-1]
    p, done = t.plan, last.step is Step.CLOSED
    return BotTrade(
        trade_id=p.trade_id, source=p.source, symbol=p.symbol, side=p.side,
        qty=t.filled or p.qty, leverage=p.leverage, sent_at=first.at, first_stop=p.stop,
        stop=t.stop, exit_at=p.exit_at, closed_at=last.at if done else None,
        entry=last.entry if done else None, exit=last.price if done else None,
        result=net(last) if done else None, fee=last.fee if done else None,
        funding=last.funding if done else None, reason=last.reason if done else None)


def by_day(done: Sequence[BotTrade]) -> tuple[PnlDay, ...]:
    """``done`` cũ → mới, nên các ngày cũng cũ → mới."""
    days: dict[date, list[BotTrade]] = {}
    for t in done:
        days.setdefault(t.closed_at.date(), []).append(t)
    return tuple(PnlDay(day=d, closed=len(ts), partial=any(t.result is None for t in ts),
                        result=sum((t.result for t in ts if t.result is not None), Decimal(0)))
                 for d, ts in days.items())


def by_rule(done: Sequence[BotTrade]) -> tuple[RuleResult, ...]:
    """Lệnh tập trước, rồi các luật theo thứ tự luân phiên; luật chưa đóng lệnh nào vẫn có dòng."""
    out = []
    for source in (drill.DRILL, *rotation.ORDER):
        mine = [t for t in done if t.source == source]
        known = [t.result for t in mine if t.result is not None]
        out.append(RuleResult(source=source, closed=len(mine), unknown=len(mine) - len(known),
                              result=sum(known, Decimal(0))))
    return tuple(out)


def turn_at(now: datetime) -> Turn:
    until = rotation.ends(now)
    return Turn(strategy=rotation.turn(now), until=until, then=rotation.turn(until))


class DemoBot:
    def __init__(self, repo: SqlRepository, desk: DemoDesk, *, clock: Clock,
                 safety: Callable[[], SafetyState], may_open: Callable[[str], bool],
                 **timing: Any) -> None:
        """``timing``: đồng hồ đếm và cách chờ của ``Keeper``, chỉ để thử."""
        self.desk, self.store = desk, ExecutionStore(repo)
        self.ledger = RiskLedger(repo, clock=clock, book=DEMO)
        self.profiles = RiskProfileStore(repo, DEMO)
        self._safety, self._clock = safety, clock
        bars = CandleStore(repo)

        def candles(symbol: str, now: datetime) -> list[Candle]:
            return bars.read(Series(MARKET_ENV, symbol, breakout.TIMEFRAME), as_of=now,
                            limit=max(breakout.EXIT_BARS, reversal.LOOK_BACK))
        self.keeper = Keeper(desk, self.store, may_open=may_open, clock=clock,
                             halted=self._halted, **timing)
        self.auto = Auto(self.keeper, desk, self.store, self.ledger, DecisionStore(repo),
                         active=lambda: safety() is SafetyState.ACTIVE, may_open=may_open,
                         candles=candles, clock=clock)
        self.keeper.after = self.auto.step

    def _halted(self) -> bool:
        """Không đọc được DB thì chưa coi là dừng khẩn: việc canh SL phải chạy tiếp."""
        try:
            return self._safety() is SafetyState.HALTED
        except SQLAlchemyError:
            return False

    def profile(self):
        return next(iter(self.profiles.history(1)), None)

    def drilling(self) -> bool:
        return self.store.closed(drill.DRILL) < drill.NEEDED

    def kick(self) -> None:
        self.keeper.kick()

    def start(self) -> None:
        self.keeper.start()

    def stop(self) -> None:
        self.keeper.stop()
        self.desk.close()

    def _open(self) -> OpenTrade | None:
        t = self.keeper.trade
        if t is None or t.end is not None:
            return None
        events = self.store.events(t.plan.trade_id)
        if not events:
            return None
        seen = self.desk.shown.get(t.plan.symbol)
        numbers = {} if seen is None else dict(
            mark=seen.mark, liquidation=seen.liquidation or None, margin=seen.margin,
            unrealized=seen.unrealized)
        return OpenTrade(**summary(events).model_dump(exclude={"entry", "stop"}), stop=t.stop,
                         entry=seen.entry if seen else None, filled=t.filled is not None,
                         protected=t.safe, closing=t.must_close, **numbers)

    def view(self) -> BotView:
        every = [summary(e) for e in self.store.history()]
        done = [t for t in every if t.closed_at is not None]
        return BotView(
            setup=BotSetup.READY, safety=self._safety(), waiting=self.auto.waiting,
            problem=self.keeper.problem, read_at=self.keeper.read_at, balance=self.auto.balance,
            drills=sum(t.source == drill.DRILL for t in done), drills_needed=drill.NEEDED,
            trade=self._open(), profile=self.profile(), budget=self.ledger.budget(),
            history=tuple(done[::-1][:SHOWN]), more=max(0, len(done) - SHOWN), days=by_day(done),
            turn=turn_at(self._clock()), rules=by_rule(done))
