"""Bàn thử phần giữ lệnh (EXE-03): sàn giả, sổ thật, và chỗ để **giết** chương trình ở từng điểm."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
from binance_gateway.ratelimit import RateGuard
from sqlalchemy.exc import OperationalError

from crypto_trading.common.enums import SafetyState, Side
from crypto_trading.common.ids import new_id
from crypto_trading.config.demo_trade import load_demo_trade
from crypto_trading.contracts.execution import OrderPlan, Step, TradeEvent
from crypto_trading.contracts.records import SafetyTransition
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.execution.keeper import Keeper
from crypto_trading.storage.execution import ExecutionStore
from crypto_trading.storage.repository import INITIAL_SAFETY, SqlRepository
from tests.demo_exchange import DemoExchange

D = Decimal
KEYS = load_demo_trade({"CT_DEMO_TRADE_API_KEY": "Kd3" + "k" * 61,
                        "CT_DEMO_TRADE_API_SECRET": "Sd7" + "s" * 61})
ORDER, ALGO = ("POST", "/fapi/v1/order"), ("POST", "/fapi/v1/algoOrder")
READY = "USER_RESUME"
LOST = httpx.ReadTimeout("x")
_n = iter(range(1, 10**9))


class Died(BaseException):
    """Máy sập: không ``except Exception`` nào bắt được."""


class Store(ExecutionStore):
    def __init__(self, repo: SqlRepository, rig: Rig) -> None:
        super().__init__(repo)
        self._rig = rig

    def _guard(self, name: str, action: Any) -> Any:
        self._rig.point(f"trước {name}")
        if self._rig.db_down:
            raise OperationalError(name, {}, Exception("mất DB"))
        out = action()
        self._rig.point(f"sau {name}")
        return out

    def latest(self) -> list[TradeEvent]:
        return self._guard("đọc sổ", super().latest)

    def begin(self, e: TradeEvent) -> None:
        self._guard("ghi SEND", lambda: ExecutionStore.begin(self, e))

    def add(self, e: TradeEvent, safety: SafetyState | None = None) -> None:
        self._guard(f"ghi {e.step}", lambda: ExecutionStore.add(self, e, safety))

    def stop_bot(self, state: SafetyState, reason: str, at: Any) -> None:
        self._guard("dừng bot", lambda: ExecutionStore.stop_bot(self, state, reason, at))


class Rig:
    def __init__(self, repo: SqlRepository, ex: DemoExchange | None = None) -> None:
        self.repo, self.ex = repo, ex or DemoExchange()
        self.allow: Any = lambda symbol: True
        self.db_down = False
        self.halt = False
        self.points: list[str] = []
        self.die_at: int | None = None
        self.resume()
        self.boot()

    def resume(self) -> None:
        """Người dùng bấm Mở lại."""
        last = self.repo.last_safety()
        if last is None or last.to_state is not SafetyState.ACTIVE:
            self.repo.append_safety(SafetyTransition(
                transition_id=new_id("st"), prev_transition_id=last and last.transition_id,
                from_state=last.to_state if last else INITIAL_SAFETY, to_state=SafetyState.ACTIVE,
                reason_code=READY, trigger_source="test", actor="test", at=self.ex.clock(),
                policy_version="test-1"))

    def boot(self) -> Keeper:
        ex = self.ex
        self.guard = RateGuard(ex.clock)
        self.desk = DemoDesk(KEYS, guard=self.guard, clock=ex.clock,
                             transport=httpx.MockTransport(self._call))
        self.store = Store(self.repo, self)
        self.keeper = Keeper(self.desk, self.store, may_open=lambda s: self.allow(s),
                             halted=lambda: self.halt,
                             clock=ex.clock, mono=ex.mono, pause=ex.pause)
        return self.keeper

    def point(self, name: str) -> None:
        self.points.append(name)
        if self.die_at is not None and len(self.points) == self.die_at:
            raise Died(name)

    def _call(self, req: httpx.Request) -> httpx.Response:
        name = f"{req.method} {req.url.path}"
        self.point(f"trước {name}")
        out = self.ex(req)
        self.point(f"sau {name}")
        return out

    # --- kịch bản -------------------------------------------------------------------------------

    def plan(self, side: Side = Side.LONG, **over: Any) -> OrderPlan:
        long = side is Side.LONG
        return OrderPlan(**({
            "trade_id": f"{next(_n):024x}" + "0" * 16, "source": "test-1", "symbol": "ETHUSDT",
            "side": side, "qty": D("0.020"), "stop": D(1530 if long else 1570), "leverage": 20,
            "worst_price": D(1553 if long else 1547),
            "valid_until": self.ex.clock() + timedelta(minutes=1)} | over))

    def run(self, seconds: float) -> None:
        """Các nhịp nối nhau như luồng thật."""
        end = self.ex.t + seconds
        while self.ex.t < end:
            self.ex.pause(self.keeper.keep())

    def settle(self, limit: float = 200) -> None:
        """Chạy tới khi lệnh xong hoặc đang có SL."""
        end = self.ex.t + limit
        while True:
            wait = self.keeper.keep()
            t = self.keeper.trade
            if t is None or t.end is not None or (t.safe and wait > 1):
                return
            assert self.ex.t < end, (t, self.keeper.problem)
            self.ex.pause(wait)

    # --- nhìn lại -------------------------------------------------------------------------------

    @property
    def steps(self) -> list[Step]:
        return [e.step for e in ExecutionStore(self.repo).latest()]

    @property
    def last(self) -> TradeEvent:
        return ExecutionStore(self.repo).latest()[-1]

    @property
    def stopped(self) -> tuple[SafetyState, str] | None:
        """Bot bị phần giữ lệnh dừng vì gì; ``None`` = chưa bị dừng."""
        last = self.repo.last_safety()
        assert last is not None
        return None if last.reason_code == READY else (last.to_state, last.reason_code)

    @property
    def entries(self) -> list[dict[str, str]]:
        return [p for p in self.ex.sent(*ORDER) if p["reduceOnly"] == "false"]

    @property
    def held(self) -> Decimal:
        return self.ex.amt["ETHUSDT"]
