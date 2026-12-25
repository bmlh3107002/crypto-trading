"""Dựng app từ biến môi trường — dùng cho ``uvicorn --factory`` (dev và Docker).

    uvicorn --factory crypto_trading.api.main:create_app_from_env

Trình tự khởi động (mặc định an toàn):
1. Đọc cấu hình: ``CT_DATABASE_URL``, ``CT_BINANCE_ENV``, ``CT_PUBLIC_URL``,
   ``CT_DASHBOARD_PASSWORD_HASH``. Thiếu / sai → không khởi động (0-C06).
2. Log JSON có che bí mật.
3. Chạy migration Alembic tới ``head`` (DB-01).
4. Quy tắc khôi phục (DB-03): ACTIVE → PAUSED, HALTED giữ, mode → PAPER; lịch sử Safety hỏng → dừng.

5. MAINNET: khóa Binance bắt buộc có và đúng định dạng (không thì không khởi động).
6. Kiểm quyền khóa (SEC-04) ở luồng nền khi app lên: ``FAILED`` / 418 → HALT; ``UNKNOWN`` → thử lại
   có backoff (``ops/key_monitor.py``).
7. Theo dõi đồng hồ (OPS-07) ở luồng nền: đồng hồ máy + lệch với server Binance
   (``CT_MAX_SERVER_SKEW_MS``, mặc định 1.000, chỉ được siết; sai → không khởi động).
8. Kết nối "có mặt" + khóa advisory (DB-04): lệnh khôi phục nhận ra backend đang chạy; backend thứ
   hai trên cùng DB không khởi động. ``CT_BACKUP_STATUS_DIR`` (tùy chọn): thư mục sao lưu (chỉ
   đọc) → Dashboard hiện tình trạng sao lưu + dung lượng ổ chứa bản sao lưu.
9. Nạp nến (ING-04) ở luồng nền từ dữ liệu công khai của MAINNET (DEC-12), không phụ thuộc
   ``CT_BINANCE_ENV``.
10. Giá sống (ING-05, ING-07) qua WebSocket công khai của MAINNET; ghi chênh lệch mỗi phút
    (ING-13). Bộ lọc sàn (ING-06) đọc mỗi giờ cho cả môi trường đặt lệnh lẫn MAINNET.
    Funding, open interest, long/short (ING-08, ING-09) mỗi giờ.
11. Lịch kinh tế Mỹ (ING-10) từ Fed, BEA mỗi 6 giờ và bảng BLS chép tay. Tin Fed mỗi 10 phút, trạng
    thái hệ thống Binance mỗi phút (ING-11).
12. Nến 5 phút của MAINNET mỗi 15 giây để canh biến động mạnh (FAST-04).
13. Cảnh báo Telegram (NTF-02) nếu đã điền ``CT_TELEGRAM_BOT_TOKEN`` và ``CT_TELEGRAM_CHAT_ID``.
    Thiếu hoặc sai → backend vẫn chạy, chỉ không có tin.
14. Bot tự đánh bằng tiền giả (GĐ9) nếu ``CT_BINANCE_ENV=TESTNET`` và đã điền khóa sàn demo
    ``CT_DEMO_TRADE_API_KEY``, ``CT_DEMO_TRADE_API_SECRET``. Không có thì các phần khác vẫn chạy.
15. Xem tài khoản người dùng (MAN-03) mỗi 10 giây nếu đã điền ``CT_ACCOUNT_ENV`` và khóa riêng chỉ
    để xem. Không phụ thuộc ``CT_BINANCE_ENV``. Thiếu hoặc sai → backend vẫn chạy.

Mỗi host Binance có **một** ``RateGuard`` dùng chung cho mọi client (418 ở đâu cũng HALT, và sau đó
không client nào gửi tiếp tới host đó).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from fastapi import FastAPI

from crypto_trading.account.feed import AccountFeed, AccountStatus
from crypto_trading.api.app import SAFETY_POLICY, create_app
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import utcnow
from crypto_trading.config.account import AccountConfig, load_account
from crypto_trading.config.auth import load_auth_config
from crypto_trading.config.binance import (
    BinanceCredentials,
    ConfigError,
    endpoints_for,
    load_binance_env,
    load_credentials,
)
from crypto_trading.config.demo_trade import DemoTradeSetup, load_demo_trade
from crypto_trading.config.telegram import TelegramSetup, load_telegram
from crypto_trading.execution.desk import DemoDesk
from crypto_trading.ingestion.announcement_feed import AnnouncementFeed
from crypto_trading.ingestion.candle_feed import MARKET_ENV, SYMBOLS, CandleFeed
from crypto_trading.ingestion.live import LiveFeed, LivePrices
from crypto_trading.ingestion.official_feed import OfficialFeed, official_feed
from crypto_trading.ingestion.positioning import PositioningFeed
from crypto_trading.ingestion.rules_feed import RulesFeed
from crypto_trading.ingestion.spread import SpreadRecorder
from crypto_trading.notify.sender import TelegramSender
from crypto_trading.notify.telegram import TelegramClient
from crypto_trading.ops.clock import ClockConfigError, ClockMonitor, load_max_server_skew
from crypto_trading.ops.disk import DEFAULT_PATHS
from crypto_trading.ops.key_monitor import KeyCheckMonitor, binance_guard, binance_key_check
from crypto_trading.ops.logging import configure_logging
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.account_trades import TradeStore
from crypto_trading.storage.candles import CandleStore
from crypto_trading.storage.market_facts import RulesStore, SpreadStore
from crypto_trading.storage.metrics import MetricStore
from crypto_trading.storage.notices import NoticeStore
from crypto_trading.storage.official import CalendarStore, CheckStore, NewsStore
from crypto_trading.storage.presence import BackendPresence
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.startup import apply_startup

if TYPE_CHECKING:
    from binance_gateway.client import BinanceReadClient
    from binance_gateway.ratelimit import RateGuard

DB_VAR = "CT_DATABASE_URL"
BACKUP_DIR_VAR = "CT_BACKUP_STATUS_DIR"
ALEMBIC_VAR = "CT_ALEMBIC_INI"
log = logging.getLogger("crypto_trading.startup")


def _alembic_ini(env: Mapping[str, str]) -> Path:
    p = Path(env.get(ALEMBIC_VAR) or Path(__file__).resolve().parents[3] / "alembic.ini")
    if not p.is_file():
        raise ConfigError(f"Không thấy alembic.ini ({ALEMBIC_VAR})")
    return p


def migrate(url: str, ini: Path) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def create_app_from_env(env: Mapping[str, str] | None = None) -> FastAPI:
    env = os.environ if env is None else env
    configure_logging(env.get("CT_LOG_LEVEL", "INFO"))
    url = env.get(DB_VAR)
    if not url:
        raise ConfigError(f"Thiếu {DB_VAR}")
    benv = load_binance_env(env)
    auth_cfg = load_auth_config(env)
    if benv is BinanceEnv.MAINNET:
        load_credentials(env)  # thiếu / sai định dạng → ConfigError, không khởi động (0-C06)
    try:
        max_skew = load_max_server_skew(env)
    except ClockConfigError as e:
        raise ConfigError(str(e)) from None
    migrate(url, _alembic_ini(env))
    repo = SqlRepository.from_url(url)
    result = apply_startup(repo)
    log.info("khởi động", extra={"safety": result.safety.value, "mode": result.mode.value,
                                  "binance_env": benv.value})
    acc = load_account(env)
    log.info("xem tài khoản", extra={"setup": acc.setup.value,
                                       "account_env": acc.env.value if acc.env else None})
    demo = load_demo_trade(env)
    log.info("bot tiền giả", extra={
        "setup": demo.value if isinstance(demo, DemoTradeSetup) else "READY"})
    m = build_monitors(env, benv, SafetySupervisor(repo, SAFETY_POLICY), max_skew, repo, acc)
    backup_dir = env.get(BACKUP_DIR_VAR) or None
    disks = DEFAULT_PATHS + ((("backup", backup_dir),) if backup_dir else ())
    tg = load_telegram(env)
    log.info("Telegram", extra={"setup": tg.setup.value})
    sender = (TelegramSender(TelegramClient(tg.token, tg.chat_id), NoticeStore(repo), benv.value)
              if tg.setup is TelegramSetup.READY else None)
    return create_app(repo, auth_cfg, binance_env=benv, key_monitor=m.key,
                      clock_monitor=m.clock, candle_feed=m.candles, live_feed=m.live,
                      rules_feed=m.rules, spread=m.spread, positioning=m.positioning,
                      official=m.official, disk_paths=disks,
                      presence=BackendPresence.from_url(url), backup_status_dir=backup_dir,
                      guards=m.guards, telegram=sender, telegram_setup=tg.setup,
                      account=m.account, account_setup=acc.setup,
                      announcements=m.announcements, demo_keys=demo,
                      demo_desk=lambda keys: DemoDesk(keys, guard=m.orders, clock=utcnow))


class Monitors(NamedTuple):
    key: KeyCheckMonitor
    clock: ClockMonitor
    candles: CandleFeed
    live: LiveFeed
    rules: RulesFeed
    spread: SpreadRecorder
    positioning: PositioningFeed
    official: OfficialFeed
    guards: tuple[RateGuard, ...]
    #: Host sẽ nhận lệnh (``CT_BINANCE_ENV``).
    orders: RateGuard
    account: AccountFeed | None = None
    announcements: AnnouncementFeed | None = None


def build_monitors(env: Mapping[str, str], benv: BinanceEnv, safety: SafetySupervisor,
                   max_skew: timedelta, repo: SqlRepository,
                   acc: AccountConfig | None = None) -> Monitors:
    """Kiểm khóa + đồng hồ + nạp nến, dùng **chung** guard theo host (418 ở đâu cũng chặn mọi
    client tới host đó)."""
    fapi_guard, sapi_guard = binance_guard(safety), binance_guard(safety)
    key_monitor = KeyCheckMonitor(binance_key_check(env, benv, safety, fapi_guard=fapi_guard,
                                                    sapi_guard=sapi_guard), safety)
    # Nến lấy từ MAINNET (DEC-12). Cùng host với đồng hồ khi CT_BINANCE_ENV=MAINNET → cùng guard.
    market_guard = fapi_guard if benv is MARKET_ENV else binance_guard(safety)
    market = binance_time_client(MARKET_ENV, market_guard, max_skew)
    candle_feed = CandleFeed(market, CandleStore(repo), close=market.close)
    spread = SpreadRecorder(SpreadStore(repo), MARKET_ENV)
    prices = LivePrices(SYMBOLS, on_bar_closed=candle_feed.kick, on_quote=spread.add)
    # 418 lúc bắt tay WebSocket = IP bị cấm → cấm luôn REST cùng guard + HALT.
    live_feed = LiveFeed(endpoints_for(MARKET_ENV).futures_ws, prices,
                         on_ban=lambda: market_guard.after_response(418, {}))
    # Bộ lọc: sàn sẽ nhận lệnh (benv) + sàn lấy dữ liệu (biết khi cặp bị ngừng).
    info = {e: binance_time_client(e, fapi_guard if e is benv else market_guard, max_skew)
            for e in dict.fromkeys((benv, MARKET_ENV))}
    rules = RulesFeed(info, RulesStore(repo), SYMBOLS,
                      close=lambda: [c.close() for c in info.values()] and None)
    stats = binance_time_client(MARKET_ENV, market_guard, max_skew)
    positioning = PositioningFeed(stats, MetricStore(repo), MARKET_ENV, SYMBOLS,
                                  close=stats.close)
    # Trạng thái hệ thống: sàn thật (testnet không có /sapi), công khai, chung guard với kiểm khóa.
    system = public_client(endpoints_for(MARKET_ENV).sapi_rest or "", sapi_guard, max_skew)
    guards = {benv: fapi_guard, MARKET_ENV: market_guard}
    account = announcements = None
    if acc is not None and acc.env is not None and acc.credentials is not None:
        guard = guards.setdefault(acc.env, binance_guard(safety))
        account = account_feed(acc.env, acc.credentials, guard, sapi_guard, max_skew,
                               IncomeStore(repo), TradeStore(repo))
        announcements = announcement_feed(acc.env, acc.credentials, guard, sapi_guard, max_skew,
                                          NewsStore(repo), account)
    return Monitors(key_monitor, ClockMonitor(binance_time_client(benv, fapi_guard, max_skew)),
                    candle_feed, live_feed, rules, spread, positioning,
                    official_feed(CalendarStore(repo), NewsStore(repo), CheckStore(repo), system,
                                  system.close),
                    tuple({id(g): g for g in (fapi_guard, sapi_guard, market_guard,
                                              *guards.values())}.values()), fapi_guard, account,
                    announcements)


def account_feed(aenv: BinanceEnv, keys: BinanceCredentials, guard: RateGuard,
                 sapi_guard: RateGuard, max_skew: timedelta,
                 store: IncomeStore | None = None,
                 trades: TradeStore | None = None) -> AccountFeed:
    """Hai client dùng chung một số đo giờ. Kiểm quyền khóa chỉ có ở sàn thật."""
    fapi = binance_time_client(aenv, guard, max_skew)
    host = endpoints_for(aenv).sapi_rest
    sapi = public_client(host, sapi_guard, max_skew) if host else None
    if sapi is not None:
        sapi.server_clock = fapi.server_clock
    return AccountFeed(aenv, keys, fapi, sapi, store=store, trades=trades)


def announcement_feed(aenv: BinanceEnv, keys: BinanceCredentials, guard: RateGuard,
                      sapi_guard: RateGuard, max_skew: timedelta, news: NewsStore,
                      account: AccountFeed) -> AnnouncementFeed | None:
    """Kênh thông báo của Binance (ING-11), dùng chính khóa chỉ để xem. Sàn thử nghiệm không có.
    Bắt tay hỏng vì 418 / 429 thì guard chung của host lo, như mọi nơi khác."""
    from binance_gateway.announcements import listen

    host = endpoints_for(aenv).sapi_rest
    if host is None:
        return None
    http = binance_time_client(aenv, guard, max_skew)

    def allowed() -> bool:
        v = account.view()
        return v.key_checked_at is not None and v.status is not AccountStatus.KEY_UNSAFE
    return AnnouncementFeed(
        partial(listen, host.replace("https://", "wss://", 1), keys.api_key, keys.api_secret,
                clock=http.server_clock, guard=sapi_guard),
        news, allowed=allowed, sync_time=http.sync_time, close=http.close)


def binance_time_client(benv: BinanceEnv, guard: RateGuard, max_skew: timedelta,
                        transport: object | None = None) -> BinanceReadClient:
    """Client fapi cho endpoint công khai (đo giờ, nến): không cần, không giữ khóa."""
    return public_client(endpoints_for(benv).futures_rest, guard, max_skew, transport)


def public_client(url: str, guard: RateGuard, max_skew: timedelta,
                  transport: object | None = None) -> BinanceReadClient:
    from binance_gateway.client import BinanceReadClient
    from binance_gateway.clock import ServerClock

    return BinanceReadClient(url, guard=guard,
                             server_clock=ServerClock(utcnow, max_skew=max_skew),
                             transport=transport)
