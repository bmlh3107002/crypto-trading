"""Ứng dụng FastAPI (khung — SEC-02). Thêm route mới: mặc định **cần đăng nhập** (dependency toàn
cục); route công khai phải thêm vào ``auth.web.PUBLIC_PATHS`` và sửa test liệt kê route.

Nguồn: gold_trading@72b7dd2 ``api/app.py`` (``create_app(repo)``, ``TrustedHostMiddleware``,
dependency toàn cục). Chỉ chép phần khung; route nghiệp vụ thêm ở việc tương ứng.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from binance_gateway.errors import GatewayError
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from crypto_trading.account.books import LossBooks
from crypto_trading.account.entries import EntrySources, EntryWatch
from crypto_trading.account.feed import AccountFeed
from crypto_trading.account.parse import BadData
from crypto_trading.account.review import Reviews
from crypto_trading.api import account as account_api
from crypto_trading.api import analysis as analysis_api
from crypto_trading.api import blocks as blocks_api
from crypto_trading.api import bot as bot_api
from crypto_trading.api import market as market_api
from crypto_trading.api import market_view as market_view_api
from crypto_trading.api import official as official_api
from crypto_trading.api import orchestrator as orchestrator_api
from crypto_trading.api import risk as risk_api
from crypto_trading.api import safety as safety_api
from crypto_trading.api import strategy as strategy_api
from crypto_trading.api import trade_check as trade_check_api
from crypto_trading.auth.web import AuthService
from crypto_trading.common.enums import (
    BinanceEnv,
    EconomicEvent,
    SafetyState,
    SourceStatus,
    Timeframe,
    TradingMode,
)
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.account import AccountSetup
from crypto_trading.config.auth import AuthConfig
from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.config.demo_trade import DemoTradeSetup
from crypto_trading.config.telegram import TelegramSetup
from crypto_trading.contracts.demo_bot import BotSetup
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.contracts.symbol_rules import SymbolRules
from crypto_trading.execution.bot import DemoBot, setup_of
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.fusion.market_view import view_at
from crypto_trading.ingestion.candle_feed import SYMBOLS, CandleFeed
from crypto_trading.ingestion.live import LiveFeed, Quote
from crypto_trading.ingestion.official_feed import OfficialFeed
from crypto_trading.ingestion.positioning import PositioningFeed
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ingestion.spread import SpreadRecorder
from crypto_trading.modes.manager import ModeManager
from crypto_trading.notify.bot_trades import BotSources, BotTrades
from crypto_trading.notify.daily import Daily, DailySources
from crypto_trading.notify.held import Held, HeldSources
from crypto_trading.notify.my_day import MyDay
from crypto_trading.notify.orders import Orders, OrderSources, enabled, recent_proposals
from crypto_trading.notify.sender import SenderState, TelegramSender
from crypto_trading.notify.watch import AlertWatcher, Sources
from crypto_trading.ops.backup_status import BackupInfo, BackupState, backup_info
from crypto_trading.ops.clock import BinanceClockState, ClockMonitor, HostState
from crypto_trading.ops.disk import DEFAULT_PATHS, DiskState, DiskUsage, disk_usage
from crypto_trading.ops.key_monitor import KeyCheckMonitor, KeyCheckSnapshot, KeyCheckView
from crypto_trading.ops.logging import CorrelationMiddleware
from crypto_trading.orchestrator.approver import ApprovalSources, Approver, strategy_results
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import JobRunner
from crypto_trading.orchestrator.scanner import EventScanner
from crypto_trading.safety.block_recorder import BlockRecorder
from crypto_trading.safety.entry_gate import BlockReason, EntryGate
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.account_trades import TradeStore
from crypto_trading.storage.alerts import AlertFacts
from crypto_trading.storage.block_log import BlockLogStore
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.event_log import EventLogStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.market_facts import RulesStore, SpreadStore
from crypto_trading.storage.metrics import MetricStore
from crypto_trading.storage.notices import NoticeStore, Once
from crypto_trading.storage.official import CalendarStore, NewsStore
from crypto_trading.storage.presence import BackendPresence
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.risk_ledger import RiskLedger
from crypto_trading.storage.risk_profile import DEMO, RiskProfileStore
from crypto_trading.storage.startup import StartupError

if TYPE_CHECKING:
    from binance_gateway.ratelimit import RateGuard

SAFETY_POLICY = "safety-1"
ALERTS_FRESH = timedelta(minutes=2)
log = logging.getLogger("crypto_trading.api")
DB_ERROR_DETAIL = "Không đọc/ghi được DB (ổ đĩa đầy hoặc DB lỗi) — thao tác CHƯA có hiệu lực"


class Health(BaseModel):
    status: str


class ClockView(BaseModel):
    """OPS-07. ``binance_signing_allowed`` = được ký request (GĐ9 dùng); ``False`` khi chưa đo."""
    host_state: HostState
    host_offset_s: float | None
    host_sources: int
    host_measured_at: datetime | None
    binance_state: BinanceClockState
    binance_offset_ms: int | None
    binance_rtt_ms: int | None
    binance_measured_at: datetime | None
    max_server_skew_ms: int
    binance_signing_allowed: bool


class DiskView(BaseModel):
    name: str
    state: DiskState
    used_pct: float | None
    free_gb: float | None


class BackupView(BaseModel):
    """DB-04. ``finished_at`` = lần chạy gần nhất (thành công hoặc lỗi, theo ``state``)."""
    state: BackupState
    finished_at: datetime | None
    file: str | None
    count: int | None
    interval_hours: int | None


class CandleSourceView(BaseModel):
    """ING-04. ``missing`` = số khoảng thiếu nến; ``error`` = mã lỗi lần nạp gần nhất."""
    symbol: str
    timeframe: Timeframe
    status: SourceStatus
    last_open: datetime | None
    missing: int
    synced_at: datetime | None
    error: str | None


class EntryBlockOut(BaseModel):
    """FAST-01. ``symbol`` = ``None``: mọi cặp. ``until`` = ``None``: tới khi hết nguyên nhân."""
    reason: BlockReason
    symbol: str | None
    event: EconomicEvent | None
    until: datetime | None


class IpBanView(BaseModel):
    """0-C20. ``until`` = giờ hết cấm theo lời Binance; ``None`` = không biết, không đoán."""
    until: datetime | None


class Status(BaseModel):
    safety: SafetyState
    mode: TradingMode
    #: Có ít nhất một cặp được mở lệnh mới (Safety ACTIVE và không bị ``entry_blocks`` chặn).
    allows_new_orders: bool
    allowed_symbols: list[str]
    #: Lý do đang chặn mở lệnh mới, ngoài công tắc Safety.
    entry_blocks: list[EntryBlockOut]
    binance_env: BinanceEnv
    #: Binance đang cấm IP (418) kể từ lúc backend khởi động. ``None`` = chưa bị. Khởi động lại thì
    #: mất thông tin này, nhưng Safety vẫn HALTED với lý do ``IP_BANNED``.
    ip_ban: IpBanView | None
    #: Kết quả kiểm quyền khóa lần gần nhất (SEC-04). ``NOT_RUN`` = chưa chạy, ``RUNNING`` = đang
    #: chạy lần đầu. Mã lý do / cảnh báo (không chứa bí mật) để Dashboard giải thích.
    api_key_check: KeyCheckView
    api_key_reasons: list[str]
    api_key_warnings: list[str]
    #: ``BINANCE`` chỉ khi **mọi** chuỗi nến đã có dữ liệu; không thì ``NONE``. Còn mới / đủ hay
    #: không xem ``candle_sources``.
    market_data: Literal["NONE", "SAMPLE", "BINANCE"]
    #: ``None`` = chưa có bộ theo dõi đồng hồ (test / chưa nối).
    clock: ClockView | None
    disks: list[DiskView]
    backup: BackupView
    candle_sources: list[CandleSourceView]
    #: ING-12: nguồn chính thức. Rỗng = không chạy → coi như chưa biết.
    official_sources: list[official_api.OfficialSourceView]
    telegram: TelegramView


class TelegramView(BaseModel):
    """NTF-06. Không bao giờ chứa token hay chat ID."""
    setup: TelegramSetup
    #: Luồng cảnh báo vừa xét xong trong 2 phút qua. ``False`` = sẽ không có cảnh báo nào.
    watching: bool
    last_sent_at: datetime | None
    #: Lỗi đang có; ``None`` = lần gửi cuối tốt hoặc chưa gửi lần nào.
    error: str | None
    #: Lỗi gần nhất từ lúc backend khởi động, kể cả khi đã gửi được lại.
    last_error: str | None
    error_at: datetime | None
    #: Số tin đang chờ gửi; ``None`` = không đọc được hàng đợi.
    waiting: int | None
    #: Chiến lược được phép báo vào lệnh. Rỗng = phần này đang tắt (DEC-47).
    order_strategies: list[str]


def create_app(
    repo: SqlRepository,
    auth_config: AuthConfig,
    *,
    binance_env: BinanceEnv,
    clock: Clock = utcnow,
    verify: Callable[[object], bool] | None = None,
    key_monitor: KeyCheckMonitor | None = None,
    clock_monitor: ClockMonitor | None = None,
    candle_feed: CandleFeed | None = None,
    live_feed: LiveFeed | None = None,
    rules_feed: RulesFeed | None = None,
    spread: SpreadRecorder | None = None,
    positioning: PositioningFeed | None = None,
    official: OfficialFeed | None = None,
    disk_paths: tuple[tuple[str, str], ...] = DEFAULT_PATHS,
    presence: BackendPresence | None = None,
    backup_status_dir: str | None = None,
    guards: Sequence[RateGuard] = (),
    telegram: TelegramSender | None = None,
    telegram_setup: TelegramSetup = TelegramSetup.OFF,
    account: AccountFeed | None = None,
    account_setup: AccountSetup = AccountSetup.OFF,
    demo_keys: BinanceCredentials | DemoTradeSetup = DemoTradeSetup.NO_KEY,
    demo_desk: Callable[[BinanceCredentials], DemoDesk] | None = None,
) -> FastAPI:
    auth = AuthService(auth_config, repo, clock=clock, verify=verify)
    # Bot tự đánh bằng tiền giả (GĐ9): chỉ có khi đang ở TESTNET **và** có khóa của sàn demo.
    demo_setup = setup_of(BinanceEnv(binance_env), demo_keys)
    demo_on = demo_setup is BotSetup.READY and demo_desk is not None
    paper = RiskLedger(repo, clock=clock)
    # Mức lỗ ngày / tuần khóa bot theo đúng sổ của tiền đang dùng để đặt lệnh.
    ledger = RiskLedger(repo, clock=clock, book=DEMO) if demo_on else paper
    safety = SafetySupervisor(repo, SAFETY_POLICY, clock=clock, loss_lock=ledger.loss_lock)
    modes = ModeManager(repo, clock=clock)
    gate = EntryGate(safety, CalendarStore(repo), NewsStore(repo), official, rules_feed,
                     live_feed.prices if live_feed is not None else None, candle_feed,
                     SYMBOLS, clock=clock)
    block_log = BlockLogStore(repo)
    recorder = BlockRecorder(gate, block_log, clock=clock)
    event_log = EventLogStore(repo)
    job_log = JobLogStore(repo)
    jobs = JobRunner(job_log, event_log, build_handlers(repo), clock=clock)
    events = EventScanner(event_log, jobs, clock=clock)

    def rules_of(symbol: str) -> SymbolRules | None:
        found = RulesStore(repo).last(BinanceEnv(binance_env), symbol)
        return found[0] if found is not None else None

    def last_profile() -> RiskProfile | None:
        return next(iter(RiskProfileStore(repo).history(1)), None)

    books = LossBooks(account, lambda: RiskProfileStore(repo).history(200)[::-1],
                      clock=clock) if account is not None else None
    reviews = None
    if account is not None:
        trade_store = TradeStore(repo)
        reviews = Reviews(account, IncomeStore(repo), trade_store, clock=clock)
        account.on_read = EntryWatch(EntrySources(
            gate.blocks, lambda: books.view().book, last_profile,
            lambda e: trade_store.add_entry(account.env, account.account, e))).look
    quote = live_feed.prices.quote if live_feed is not None else \
        lambda _: (None, SourceStatus.MISSING)
    bot = DemoBot(repo, demo_desk(demo_keys), clock=clock, safety=lambda: safety.state,
                  may_open=gate.allows_new_orders) if demo_on else None

    def entry_quote(symbol: str) -> tuple[Quote | None, SourceStatus]:
        """Tính cỡ lệnh theo giá xấu hơn trong hai giá: sàn thật và sàn demo (nơi nhận lệnh)."""
        q, status = quote(symbol)
        if bot is None or q is None or status is not SourceStatus.HEALTHY:
            return q, status
        try:
            mark = bot.desk.mark(symbol)
        except (GatewayError, BadData):
            return None, SourceStatus.MISSING
        return replace(q, ask=max(q.ask, mark), bid=min(q.bid, mark)), status

    approver = Approver(repo, ledger, ApprovalSources(
        results=lambda name, at: strategy_results(job_log, name, at),
        view=lambda symbol, at: view_at(job_log, symbol, at), blocks=gate.blocks,
        safety=lambda: safety.state, mode=lambda: modes.mode,
        clock_ok=lambda: clock_monitor is not None and clock_monitor.snapshot.signing_allowed,
        quote=entry_quote, profile=bot.profile if bot is not None else last_profile,
        rules=rules_of, drilling=bot.drilling if bot is not None else lambda: False),
        clock=clock, executor=bot is not None, demo=bot is not None)
    # Cảnh báo chỉ đọc các phần ở trên; không phần nào biết tới nó. Chưa cài Telegram → không chạy.
    alerts = None
    if telegram is not None:
        def backup() -> BackupInfo:
            return backup_info(backup_status_dir, clock)

        def disks() -> list[DiskUsage]:
            return [disk_usage(n, p) for n, p in disk_paths]

        facts, notice_store, env = AlertFacts(repo), NoticeStore(repo), BinanceEnv(binance_env)
        def capital() -> Decimal | None:
            p = last_profile()
            return p.paper_capital if p is not None else None

        held = Held(HeldSources(
            account.view, account.env, capital,
            lambda s: rules_feed.ends_at(account.env, s) if rules_feed is not None
            else (False, None), account.funding, books.view)) if account is not None else None
        bot_trades = BotTrades(BotSources(
            bot.store, lambda: bot.desk.shown, bot.profile, bot.ledger.budget,
            lambda: (bot.keeper.trade is not None and bot.keeper.trade.end is None,
                     bot.keeper.read_at)),
            Once(notice_store.known), env.value) if bot is not None else None
        alerts = AlertWatcher(
            Sources(gate, rules_feed, guards, key_monitor, clock_monitor, backup, disks,
                    jobs, job_log, events, recorder, SYMBOLS, held, bot_trades),
            facts, notice_store, telegram, env, clock=clock,
            daily=Daily(DailySources(gate, CalendarStore(repo), facts, notice_store, job_log,
                                     lambda: modes.mode, backup, disks, key_monitor,
                                     held.summary if held is not None else None,
                                     MyDay(reviews, books.view, held.summary, account.env)
                                     if held is not None else None,
                                     bot_trades.lines if bot_trades is not None else None),
                        env.value),
            orders=Orders(OrderSources(
                gate, lambda: safety.state, lambda name, at: recent_proposals(job_log, name, at),
                quote, last_profile, rules_of),
                Once(notice_store.known), env.value))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Giữ kết nối "có mặt" trước mọi thứ khác: backend thứ hai trên cùng DB → không chạy.
        if presence is not None and not presence.acquire():
            raise StartupError("Đã có backend khác đang chạy trên DB này (khóa có mặt bị giữ)")
        for m in (key_monitor, clock_monitor, candle_feed, live_feed, rules_feed, spread,
                  positioning, official, recorder, events, approver, bot, account, alerts,
                  telegram):
            if m is not None:
                m.start()
        try:
            yield
        finally:
            for m in (approver, bot, events, recorder, key_monitor, clock_monitor, candle_feed,
                      live_feed, rules_feed, spread, positioning, official, account):
                if m is not None:
                    m.stop()
            for m in (alerts, telegram):  # sau cùng, và không chờ lâu
                if m is not None:
                    m.stop(1.0)
            if presence is not None:
                presence.release()

    app = FastAPI(title="Crypto Trading", docs_url=None, redoc_url=None, openapi_url=None,
                  dependencies=[Depends(auth.dependency())], lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=auth_config.allowed_hosts)
    # Thêm SAU → nằm NGOÀI TrustedHost: request bị chặn (Host lạ) vẫn có log truy cập + id.
    app.add_middleware(CorrelationMiddleware)
    app.state.auth = auth
    app.state.safety = safety
    app.state.modes = modes
    app.state.entry_gate = gate
    app.state.approver = approver
    app.state.binance_env = BinanceEnv(binance_env)
    app.state.key_monitor = key_monitor
    app.state.clock_monitor = clock_monitor
    app.state.alerts = alerts
    app.state.telegram = telegram

    @app.exception_handler(SQLAlchemyError)
    async def db_error(_: Request, e: SQLAlchemyError) -> JSONResponse:
        # OPS-08: DB không ghi được (đĩa đầy...) → báo rõ, không 500 chung chung. Giao dịch đã
        # rollback → dữ liệu đã ghi trước đó không đổi. Log chỉ loại lỗi (thông điệp có thể
        # chứa câu SQL / tham số).
        log.critical("lỗi DB", extra={"error_type": type(e).__name__})
        return JSONResponse({"detail": DB_ERROR_DETAIL}, status_code=503)

    def key_snapshot() -> KeyCheckSnapshot:
        return key_monitor.snapshot if key_monitor is not None else KeyCheckSnapshot("NOT_RUN")

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        # Công khai cho healthcheck Docker: không lộ trạng thái nào. Docker gọi 10 s / lần →
        # nhân tiện giữ kết nối "có mặt" (nối lại nếu DB vừa khởi động lại).
        if presence is not None:
            presence.ensure()
        return Health(status="ok")

    def clock_view() -> ClockView | None:
        if clock_monitor is None:
            return None
        c = clock_monitor.snapshot
        return ClockView(host_state=c.host_state, host_offset_s=c.host_offset_s,
                         host_sources=c.host_sources, host_measured_at=c.host_measured_at,
                         binance_state=c.binance_state, binance_offset_ms=c.binance_offset_ms,
                         binance_rtt_ms=c.binance_rtt_ms,
                         binance_measured_at=c.binance_measured_at,
                         max_server_skew_ms=c.max_server_skew_ms,
                         binance_signing_allowed=c.signing_allowed)

    def telegram_view() -> TelegramView:
        s = telegram.state if telegram is not None else SenderState()
        at = alerts.checked_at if alerts is not None else None
        return TelegramView(
            setup=TelegramSetup.READY if telegram is not None else telegram_setup,
            watching=at is not None and abs(clock() - at) <= ALERTS_FRESH,
            order_strategies=sorted(enabled()), **vars(s))

    def ip_ban_view() -> IpBanView | None:
        ends = [g.banned_until for g in guards if g.banned]
        if not ends:
            return None
        # Nhiều máy chủ cùng cấm: chỉ nói giờ khi biết hết, và lấy giờ muộn nhất.
        known = [e for e in ends if e is not None]
        return IpBanView(until=max(known) if len(known) == len(ends) else None)

    @app.get("/api/status", response_model=Status)
    def status() -> Status:
        key = key_snapshot()
        candles = candle_feed.views if candle_feed is not None else []
        has_data = bool(candles) and all(v.last_open is not None for v in candles)
        blocks = gate.blocks()
        allowed = gate.allowed_symbols(blocks)
        return Status(safety=safety.state, mode=modes.mode,
                      allows_new_orders=bool(allowed), allowed_symbols=allowed,
                      entry_blocks=[EntryBlockOut(**vars(b)) for b in blocks],
                      binance_env=app.state.binance_env, ip_ban=ip_ban_view(),
                      api_key_check=key.status,
                      api_key_reasons=list(key.reasons), api_key_warnings=list(key.warnings),
                      market_data="BINANCE" if has_data else "NONE", clock=clock_view(),
                      candle_sources=[CandleSourceView(**vars(v)) for v in candles],
                      official_sources=[official_api.OfficialSourceView(**vars(v))
                                        for v in (official.views() if official else [])],
                      disks=[DiskView(**vars(disk_usage(n, p))) for n, p in disk_paths],
                      backup=BackupView(**vars(backup_info(backup_status_dir, clock))),
                      telegram=telegram_view())

    app.include_router(auth.router())
    app.include_router(safety_api.router(repo, safety, ledger, auth, clock,
                                         bot.kick if bot is not None else None))
    app.include_router(bot_api.router(repo, bot, demo_setup, lambda: safety.state, auth, clock))
    app.include_router(blocks_api.router(block_log, clock))
    app.include_router(orchestrator_api.router(events, jobs, event_log, job_log, clock))
    app.include_router(analysis_api.router(job_log, NewsStore(repo), clock))
    app.include_router(market_view_api.router(job_log, clock))
    app.include_router(strategy_api.router(job_log, DecisionStore(repo), clock))
    app.include_router(risk_api.router(repo, RiskProfileStore(repo), paper, job_log,
                                       RulesStore(repo), auth, clock))
    app.include_router(account_api.router(account, account_setup, books, reviews))
    app.include_router(trade_check_api.router(
        RiskProfileStore(repo), gate, rules_feed,
        live_feed.prices if live_feed is not None else None, job_log, clock, books))
    app.include_router(market_api.router(CandleStore(repo), clock, live_feed, rules_feed,
                                         SpreadStore(repo), positioning, MetricStore(repo)))
    app.include_router(official_api.router(CalendarStore(repo), official, clock,
                                           NewsStore(repo), rules_feed))
    return app
