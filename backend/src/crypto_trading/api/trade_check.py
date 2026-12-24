"""API kiểm lệnh người dùng sắp tự đặt (MAN-01). Chỉ đọc và tính: không lưu gì, không gửi lệnh, nên
không cần nhập lại mật khẩu. Vướng luật cũng không khóa được gì: đây là lời báo."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from crypto_trading.account.books import LossBooks
from crypto_trading.common.enums import BinanceEnv, SourceStatus
from crypto_trading.common.time import Clock
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.market_view import MarketView
from crypto_trading.fusion.market_view import view_at
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.ingestion.live import LivePrices
from crypto_trading.ingestion.rules_feed import RulesFeed, RulesView
from crypto_trading.risk.check import AHEAD, CheckFacts, TradeCheck, TradeToCheck, check
from crypto_trading.safety.entry_gate import EntryGate
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.storage.risk_profile import RiskProfileStore


class CheckView(BaseModel):
    check: TradeCheck
    #: Chỉ để xem, không tính là vướng luật (DEC-72).
    market: MarketView


def _fresh(v: RulesView) -> bool:
    """Bộ lọc vừa đọc được. Cặp bị sàn ngừng giao dịch cũng là đọc được: ``check`` nêu đúng lý do
    đó, không nói là chưa đọc được."""
    return v.status is SourceStatus.HEALTHY or (
        v.status is SourceStatus.INVALID and v.rules is not None and v.error == v.rules.problem)


def router(profiles: RiskProfileStore, gate: EntryGate, feed: RulesFeed | None,
           prices: LivePrices | None, jobs: JobLogStore, clock: Clock,
           books: LossBooks | None = None) -> APIRouter:
    r = APIRouter(prefix="/api/risk", tags=["risk"])

    @r.post("/check", response_model=CheckView)
    def run(body: TradeToCheck) -> CheckView:
        if body.symbol not in SYMBOLS:
            raise HTTPException(422, "Cặp không được hỗ trợ")
        now = clock()  # lấy trước khi đọc: đọc chậm thì kết quả hết hạn sớm hơn, không muộn hơn
        # Người dùng đặt lệnh ở sàn thật, bất kể CT_BINANCE_ENV.
        rules = next((v for v in (feed.views(body.symbol) if feed is not None else [])
                      if v.env is BinanceEnv.MAINNET), None)
        market = view_at(jobs, body.symbol, now)
        profile = next(iter(profiles.history(limit=1)), None)
        coming, blocks = gate.coming(AHEAD), gate.blocks()
        ledger = books.view() if books is not None else None
        # Tài khoản thử không nói gì về tiền thật.
        book = ledger.book if ledger is not None and ledger.env is BinanceEnv.MAINNET else None
        # Giá đổi nhanh nhất nên đọc sau cùng.
        mark, status = prices.mark(body.symbol) if prices is not None else (None, None)
        fresh = mark is not None and status is SourceStatus.HEALTHY
        return CheckView(market=market, check=check(body, CheckFacts(
            profile=profile, rules=rules.rules if rules is not None else None,
            rules_fresh=rules is not None and _fresh(rules),
            table=WEB_TABLES[body.symbol], mark=mark.mark if fresh else None, blocks=blocks,
            coming=coming, book=book), now=now))

    return r
