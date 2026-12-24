"""Luồng của cổng duyệt (RSK-04): đọc mọi thứ, gọi ``risk.approval.judge``, lưu quyết định.

Mỗi ``TICK`` giây xét lại các đề xuất **còn hạn** và chưa được duyệt; chỉ ghi khi lý do đổi. Được
duyệt thì dòng quyết định và dòng giữ chỗ trong sổ rủi ro nằm trong **một** transaction: không có
lệnh được duyệt mà chưa giữ chỗ, cũng không có chỗ bị giữ mà không biết vì sao.

Cổng **không gửi lệnh**. ``executor=False`` thì không đề xuất nào được duyệt. ``demo=True`` (chỉ khi
môi trường là TESTNET và có khóa sàn demo): xét theo danh sách riêng của tiền giả (DEC-80), và chỉ
luật tới lượt trong tuần của nến tín hiệu mới được duyệt (DEC-89).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import Connection

from crypto_trading.common.enums import SafetyState, Side, SourceStatus, TradingMode
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.decision import Decision, Outcome, Veto
from crypto_trading.contracts.demo_profile import DemoProfile
from crypto_trading.contracts.margin import MarginTable
from crypto_trading.contracts.market_view import MarketView
from crypto_trading.contracts.risk_ledger import LedgerEvent
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.ingestion.live import Quote
from crypto_trading.risk import policy
from crypto_trading.risk.approval import Facts, judge
from crypto_trading.safety.entry_gate import EntryBlock
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.strategy import rotation
from crypto_trading.strategy.registry import DEMO_ONLY, JOBS, PASSED, RUNNING, enabled

log = logging.getLogger("crypto_trading.approver")

TICK = 5.0
#: Dài hơn mọi hạn vào lệnh; đề xuất quá hạn bị loại theo giờ của chính nó.
LOOKBACK = timedelta(days=1)


class _Changed(RuntimeError):
    """Trong lúc duyệt, Safety hoặc hồ sơ vừa đổi: bỏ, nhịp sau xét lại."""


def strategy_results(jobs: JobLogStore, strategy: str, now: datetime) -> list[StrategyResult]:
    return [StrategyResult.model_validate(r.result) for r in
            jobs.results_between({JOBS[strategy]: strategy}, since=now - LOOKBACK, until=now)]


@dataclass(frozen=True)
class ApprovalSources:
    results: Callable[[str, datetime], Sequence[StrategyResult]]
    view: Callable[[str, datetime], MarketView]
    blocks: Callable[[], Sequence[EntryBlock]]
    safety: Callable[[], SafetyState]
    mode: Callable[[], TradingMode]
    clock_ok: Callable[[], bool]
    quote: Callable[[str], tuple[Quote | None, SourceStatus]]
    profile: Callable[[], RiskProfile | DemoProfile | None]
    #: Bộ lọc của sàn **nhận lệnh**.
    rules: Callable[[str], SymbolRules | None]
    drilling: Callable[[], bool] = lambda: False


class Approver:
    def __init__(self, repo: SqlRepository, ledger: RiskLedger, src: ApprovalSources, *,
                 clock: Clock = utcnow, passed: frozenset[str] = PASSED,
                 running: tuple[str, ...] = RUNNING, executor: bool = False,
                 demo: bool = False, turn: Callable[[datetime], str] = rotation.turn,
                 tables: Mapping[str, MarginTable] = WEB_TABLES) -> None:
        self._repo, self._ledger, self._src, self._clock = repo, ledger, src, clock
        self._store = DecisionStore(repo)
        self._passed, self._running = DEMO_ONLY if demo else enabled(passed), running
        self._executor, self._tables = executor, tables
        self._turn = turn if demo else None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> list[Decision]:
        """Trả các quyết định **chính lần gọi này vừa ghi**. Lỗi ở một đề xuất → không duyệt, các đề
        xuất khác vẫn được xét."""
        out = []
        for name in self._running:
            now = self._clock()
            results = self._src.results(name, now)
            first: dict[str, TradeProposal] = {}
            for r in results:  # sàn sửa nến rồi tính lại: giữ bản đầu tiên
                if r.proposal is not None:
                    first.setdefault(r.proposal.proposal_id, r.proposal)
            live = [p for p in first.values() if p.created_at <= now < p.expires_at]
            if not live:
                continue
            seen = self._store.latest([p.proposal_id for p in live])
            for p in sorted(live, key=lambda p: (p.bar_close, policy.PREFER.index(p.symbol))):
                old = seen.get(p.proposal_id)
                if old is not None and old.outcome is Outcome.APPROVED:
                    continue
                try:
                    d = self._decide(p, name)
                    if (d.outcome, d.reasons) != (old and old.outcome, old and old.reasons) \
                            and self._save(d):
                        out.append(d)
                except Exception as e:  # noqa: BLE001 — không quyết được thì không có lệnh
                    log.error("không xét được đề xuất lệnh", extra={
                        "error_type": type(e).__name__, "symbol": p.symbol})
        return out

    def _decide(self, p: TradeProposal, name: str) -> Decision:
        src, started = self._src, self._clock()
        # Thứ hay đổi nhất đọc sau cùng.
        results, view = src.results(name, started), src.view(p.symbol, started)
        rules, profile = src.rules(p.symbol), src.profile()
        if isinstance(profile, RiskProfile):  # số của lệnh tự đánh không nới được luật của bot
            profile = profile.capped()
        events, budget = self._ledger.events(), self._ledger.budget()
        mode, safety = src.mode(), src.safety()
        blocks = [b.reason.value for b in src.blocks() if b.symbol in (None, p.symbol)]
        quote, status = src.quote(p.symbol)
        return judge(p, Facts(
            passed=name in self._passed,
            on_turn=self._turn is None or self._turn(p.bar_close) == name,
            executor=self._executor, mode=mode, safety=safety,
            clock_ok=src.clock_ok(), blocks=blocks, view=view, results=results, ledger=events,
            price=_entry_price(p, quote, status), rules=rules, tables=self._tables,
            profile=profile, budget=budget, drilling=src.drilling()),
            started=started, now=self._clock())

    def _save(self, d: Decision) -> bool:
        p = d.proposal
        if d.outcome is Outcome.REFUSED:
            if d.reasons == (Veto.NO_ROOM.value,):  # DEC-63: chỉ vướng đúng điều này
                self._ledger.stop_if_no_room(p.proposal_id, p.symbol, p.side, d.need)
            self._store.write(d)
            return True

        # Sổ trả lại dòng cũ khi lệnh đã giữ chỗ (nơi khác vừa duyệt trước): đó không phải lần duyệt
        # này, không được báo là vừa duyệt, nếu không bên đặt lệnh sẽ gửi hai lần.
        wrote = False

        def record(conn: Connection, e: LedgerEvent) -> None:
            nonlocal wrote
            if self._repo.safety_tail(conn)[1] is not SafetyState.ACTIVE \
                    or e.profile_version != d.profile_version:
                raise _Changed
            self._store.add(conn, d)
            wrote = True
        try:
            self._ledger.reserve(p.proposal_id, p.symbol, p.side, d.order.loss_at_stop, record)
        except _Changed:
            return False
        return wrote

    # --- luồng ---------------------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as e:  # noqa: BLE001 — DB lỗi: không có lệnh, nhịp sau thử lại
                log.error("cổng duyệt không chạy được", extra={"error_type": type(e).__name__})
            self._stop.wait(TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-approver", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)


def _entry_price(p: TradeProposal, quote: Quote | None, status: SourceStatus) -> Decimal | None:
    if quote is None or status is not SourceStatus.HEALTHY:
        return None
    return quote.ask if p.side is Side.LONG else quote.bid
