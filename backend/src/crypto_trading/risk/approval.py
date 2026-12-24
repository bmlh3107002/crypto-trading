"""Cổng duyệt lệnh (RSK-04): hàm thuần, nhận mọi thứ đã đọc, trả một quyết định.

Không dừng ở lý do đầu tiên: nêu đủ mọi lý do để xem lại được. Thiếu thứ gì cũng là một lý do từ
chối, không có số mặc định nào thay thế. Thiết kế: ``docs/thiet-ke/18-cong-duyet-lenh.md``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from crypto_trading.common.enums import SafetyState, SourceStatus, TradingMode
from crypto_trading.common.ids import new_id
from crypto_trading.contracts.decision import Decision, Outcome, Veto, veto
from crypto_trading.contracts.demo_profile import DemoProfile
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.market_view import MarketView
from crypto_trading.contracts.risk_ledger import LedgerEvent, LedgerKind, RiskBudget
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.risk import policy
from crypto_trading.risk.budget import period_too_small
from crypto_trading.risk.sizing import Refusal, Refused, size_order, stop_on_tick

#: Từ lúc bắt đầu đọc tới lúc quyết lâu hơn chừng này (DB treo) → số đã cũ, không duyệt.
MAX_EVAL = timedelta(seconds=5)


@dataclass(frozen=True)
class Facts:
    """``None`` / rỗng / ``False`` luôn nghĩa là "không có", và không có thì không duyệt."""
    passed: bool
    #: Tới lượt luật này; tiền thật không luân phiên nên luôn đúng.
    on_turn: bool
    executor: bool
    mode: TradingMode
    safety: SafetyState
    clock_ok: bool
    #: Lý do đang chặn **cặp này** hoặc mọi cặp.
    blocks: Sequence[str]
    view: MarketView
    #: Mọi kết quả của chiến lược này ở nến tín hiệu, theo thứ tự ghi, của mọi cặp.
    results: Sequence[StrategyResult]
    ledger: Sequence[LedgerEvent]
    price: Decimal | None
    rules: SymbolRules | None
    tables: Mapping[str, MarginTable]
    profile: RiskProfile | DemoProfile | None
    budget: RiskBudget | None
    #: Bot tiền giả còn đang chạy lệnh tập.
    drilling: bool = False


def signal_vetoes(p: TradeProposal, results: Sequence[StrategyResult]) -> list[Veto]:
    """Tín hiệu có còn đó sau khi sàn sửa nến, và có phải nhường cặp đứng trước không (DEC-42)."""
    here = [r for r in results if r.as_of == p.bar_close and r.strategy == p.strategy]
    mine = [r for r in here if r.symbol == p.symbol]
    out = []
    if not mine or mine[-1].status is not SourceStatus.HEALTHY or mine[-1].signal is not p.side:
        out.append(Veto.SIGNAL_CHANGED)
    for s in policy.PREFER[:policy.PREFER.index(p.symbol)]:
        theirs = [r for r in here if r.symbol == s and r.status is SourceStatus.HEALTHY]
        if any(r.signal is not None for r in theirs):
            out.append(Veto.OTHER_PAIR)
        elif not theirs:  # cặp kia chưa xét xong nến này: chờ, không giành trước
            out.append(Veto.OTHER_PAIR_UNKNOWN)
    return out


def trade_open_since(events: Sequence[LedgerEvent], at: datetime) -> bool:
    """Có lệnh nào mở vào lúc ``at`` hoặc sau đó không, kể cả lệnh đã xong rồi (DEC-42)."""
    ended = {e.trade_id: e.at for e in events
             if e.kind in (LedgerKind.RELEASE, LedgerKind.CLOSE)}
    return any(e.trade_id not in ended or ended[e.trade_id] >= at
               for e in events if e.kind is LedgerKind.RESERVE)


def judge(p: TradeProposal, f: Facts, *, started: datetime, now: datetime) -> Decision:
    """``started``: lúc bắt đầu đọc ``f``; ``now``: sau khi đọc xong, ngay trước khi quyết."""
    no: list[str] = [veto(v) for v, bad in (
        (Veto.STRATEGY_NOT_PASSED, not f.passed), (Veto.NO_EXECUTOR, not f.executor),
        (Veto.MODE_NOT_PAPER, f.mode is not TradingMode.PAPER),
        (Veto.DRILLING, f.drilling), (Veto.NOT_TURN, not f.on_turn)) if bad]
    if f.safety is not SafetyState.ACTIVE:
        no.append(veto(Veto.SAFETY, f.safety))
    locked = f.budget is not None and f.budget.lock is not None
    if locked:
        no.append(veto(Veto.LOSS_LOCK))
    if not f.clock_ok:
        no.append(veto(Veto.CLOCK_BAD))
    no += dict.fromkeys(veto(Veto.BLOCKED, b) for b in f.blocks)
    if not f.view.usable_at(now):
        no.append(veto(Veto.NO_VIEW))
    no += [veto(v) for v in signal_vetoes(p, f.results)]
    if busy := trade_open_since(f.ledger, p.created_at):
        no.append(veto(Veto.TRADE_OPEN))
    if f.price is None:
        no.append(veto(Veto.NO_PRICE))
    elif bad := p.entry_problem(f.price, now):
        no.append(veto(Veto.PRICE, bad))
    table = f.tables.get(p.symbol)
    no += [veto(v) for v, bad in (
        (Veto.NO_RULES, f.rules is None), (Veto.NO_MARGIN_TABLE, table is None),
        (Veto.NO_PROFILE, f.profile is None or f.budget is None)) if bad]

    order = need = None
    if f.price is not None and f.rules is not None and table is not None \
            and f.profile is not None and f.budget is not None and not (locked or busy):
        # Một lệnh một lúc nên cả vốn hiện tại đều còn trống để ký quỹ.
        got = size_order(side=p.side, entry=f.price,
                         stop=stop_on_tick(p.side, p.stop, f.rules.tick_size),
                         risk_budget=f.budget.allowed, available=f.budget.equity,
                         max_leverage=f.profile.max_leverage, costs=policy.COSTS, rules=f.rules,
                         table=table)
        if not isinstance(got, Refused):
            order = got
        else:
            need = got.need
            full = got.reason is Refusal.BUDGET_TOO_SMALL and period_too_small(f.budget, need)
            no.append(veto(Veto.NO_ROOM) if full else veto(Veto.SIZE, got.reason))
    if not timedelta(0) <= now - started <= MAX_EVAL:
        no.append(veto(Veto.TOO_SLOW))
    return Decision(
        decision_id=new_id("dc"), policy_version=policy.VERSION, mode=f.mode,
        outcome=Outcome.REFUSED if no else Outcome.APPROVED, reasons=tuple(no), at=now, proposal=p,
        safety=f.safety, view=f.view, price=f.price, rules=f.rules, budget=f.budget,
        profile_version=f.profile.version if f.profile else None,
        max_leverage=f.profile.max_leverage if f.profile else None, order=order, need=need)
