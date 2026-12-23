"""API hồ sơ rủi ro (RPF-02) và sổ rủi ro (LED-01, chỉ đọc: người dùng không sửa sổ được).

- Lưu phải vừa nhập lại mật khẩu (DEC-07), dùng một lần, kể cả khi chỉ đổi vốn hay % rủi ro.
- Chỉ ảnh hưởng lệnh **mới**. Phần này chưa duyệt hay gửi lệnh nào.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt

from crypto_trading.common.enums import AuditOutcome, BinanceEnv, Side, SourceStatus
from crypto_trading.common.time import Clock
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.records import AuditEntry
from crypto_trading.contracts.risk_ledger import LedgerTrade, RiskBudget
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.contracts.strategy import StrategyResult
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.risk import policy
from crypto_trading.risk.calculator import CalcRefused, TradeIdea, TradeMath, calculate
from crypto_trading.risk.sizing import (
    LIQUIDATION_BUFFER,
    Costs,
    Refused,
    SizedOrder,
    size_order,
    stop_on_tick,
)
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.market_facts import RulesStore
from crypto_trading.storage.repository import SqlRepository, StaleStateError
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.storage.risk_profile import RiskProfileStore
from crypto_trading.strategy.breakout import JOB, STOP_ATR, STRATEGY

log = logging.getLogger("crypto_trading.risk")


class SaveRisk(RiskSettings):
    #: Phiên bản đang hiện trên màn hình khi bấm lưu; 0 = chưa có bản nào.
    after: Annotated[StrictInt, Field(ge=0)]


class RiskLimits(BaseModel):
    policy_version: str = policy.VERSION
    max_leverage: int = policy.MAX_LEVERAGE
    max_risk_percent: Decimal = policy.MAX_RISK_PERCENT
    max_open_risk_percent: Decimal = policy.MAX_OPEN_RISK_PERCENT
    daily_loss_percent: Decimal = policy.DAILY_LOSS_PERCENT
    weekly_loss_percent: Decimal = policy.WEEKLY_LOSS_PERCENT
    liquidation_buffer: Decimal = LIQUIDATION_BUFFER
    costs: Costs = policy.COSTS


class RiskExample(BaseModel):
    """Một lệnh **giả định** ở giá đóng nến H4 gần nhất, SL như chiến lược; không phải tín hiệu.
    Đúng một trong ``missing``, ``refused``, ``order`` có giá trị."""
    symbol: str
    side: Side
    missing: Literal["NO_ANALYSIS", "NO_RULES"] | None = None
    refused: Refused | None = None
    order: SizedOrder | None = None


class RiskView(BaseModel):
    #: ``None`` = chưa đặt → chưa được duyệt lệnh nào.
    profile: RiskProfile | None
    history: list[RiskProfile]
    limits: RiskLimits
    #: ``None`` khi chưa có hồ sơ.
    budget: RiskBudget | None
    #: Lệnh đang giữ chỗ trước, rồi 20 lệnh đã xong gần nhất.
    trades: list[LedgerTrade]
    example_stop_atr: int = int(STOP_ATR)
    examples: list[RiskExample]


class CalcView(BaseModel):
    """Đúng một trong ba có giá trị."""
    missing: Literal["NO_RULES"] | None = None
    refused: CalcRefused | None = None
    result: TradeMath | None = None


def example(p: RiskSettings, b: RiskBudget, symbol: str, side: Side, jobs: JobLogStore,
            rules: RulesStore, now: datetime) -> RiskExample:
    """Tính trên vốn hiện tại, chưa trừ phần đã lỗ trong ngày: để xem vốn có đủ không."""
    base = {"symbol": symbol, "side": side}
    raw = jobs.last_result(JOB, STRATEGY, symbol)
    t = StrategyResult.model_validate(raw) if raw else None
    if t is None or t.status_at(now) is not SourceStatus.HEALTHY:
        return RiskExample(**base, missing="NO_ANALYSIS")
    found = rules.last(BinanceEnv.MAINNET, symbol)
    if found is None:
        return RiskExample(**base, missing="NO_RULES")
    got = size_order(
        side=side, entry=t.close, risk_budget=b.per_trade, available=b.equity,
        stop=stop_on_tick(side, t.close - side.sign * STOP_ATR * t.atr, found[0].tick_size),
        max_leverage=p.max_leverage, costs=policy.COSTS, rules=found[0], table=WEB_TABLES[symbol])
    return RiskExample(**base, **{"order" if isinstance(got, SizedOrder) else "refused": got})


def router(repo: SqlRepository, store: RiskProfileStore, ledger: RiskLedger, jobs: JobLogStore,
           rules: RulesStore, auth, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/risk", tags=["risk"])

    def view() -> RiskView:
        b, history, now = ledger.budget(), store.history(), clock()
        p = history[0] if history else None
        return RiskView(
            profile=p, history=history, limits=RiskLimits(), budget=b, trades=ledger.trades(),
            examples=[example(p, b, s, side, jobs, rules, now)
                      for s in SYMBOLS for side in Side] if p and b else [])

    def audit(outcome: AuditOutcome, payload: dict) -> None:
        try:
            repo.append_audit(AuditEntry(at=clock(), actor="user", action="risk.save",
                                         outcome=outcome, payload=payload))
        except Exception:
            # Bản đã lưu tự có người và giờ. Báo lỗi ở đây sẽ nói sai là "chưa có hiệu lực".
            log.error("không ghi được audit hồ sơ rủi ro", extra={"outcome": outcome.value})

    @r.get("", response_model=RiskView)
    def get() -> RiskView:
        return view()

    @r.post("/calc", response_model=CalcView)
    def calc(body: TradeIdea) -> CalcView:
        """Tính thử (RPF-03): không lưu gì nên không cần nhập lại mật khẩu."""
        if body.symbol not in SYMBOLS:
            raise HTTPException(422, "Cặp không được hỗ trợ")
        found = rules.last(BinanceEnv.MAINNET, body.symbol)
        if found is None:
            return CalcView(missing="NO_RULES")
        got = calculate(body, costs=policy.COSTS, rules=found[0], table=WEB_TABLES[body.symbol])
        return CalcView(**{"result" if isinstance(got, TradeMath) else "refused": got})

    @r.post("", response_model=RiskView)
    def save(body: SaveRisk, request: Request) -> RiskView:
        if not auth.require_reauth(request):
            audit(AuditOutcome.REJECTED, {"reason": "REAUTH_REQUIRED"})
            raise HTTPException(403, "Phải nhập lại mật khẩu để đổi hồ sơ rủi ro")
        new = RiskSettings(**body.model_dump(exclude={"after"}))
        last = next(iter(store.history(limit=1)), None)
        if last and last.version == body.after and new.model_dump().items() <= \
                last.model_dump().items():
            audit(AuditOutcome.NOOP, {"version": last.version})
            return view()
        try:
            saved = store.save(new, after=body.after, at=clock(), actor="user")
        except StaleStateError:
            audit(AuditOutcome.REJECTED, {"reason": "STALE_VERSION", "after": body.after})
            raise HTTPException(409, "Hồ sơ vừa đổi ở nơi khác — tải lại rồi thử lại") from None
        audit(AuditOutcome.ACCEPTED, new.model_dump(mode="json") | {"version": saved.version})
        return view()

    return r
