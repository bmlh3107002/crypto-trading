"""API kết quả chiến lược cho Dashboard (STR-02), kèm quyết định của cổng duyệt cho từng đề xuất
(RSK-04). Chỉ đọc."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter
from pydantic import BaseModel

from crypto_trading.common.enums import SourceStatus
from crypto_trading.common.time import Clock
from crypto_trading.contracts.decision import DecisionNote, note
from crypto_trading.contracts.strategy import StrategyResult, TradeProposal
from crypto_trading.ingestion.candle_feed import SYMBOLS
from crypto_trading.storage.decisions import DecisionStore
from crypto_trading.storage.job_log import JobLogStore
from crypto_trading.strategy.breakout import JOB, STRATEGY

HISTORY = timedelta(days=14)


class StrategyPair(BaseModel):
    symbol: str
    #: Trạng thái **tại lúc hỏi**; ``MISSING`` = chưa xét nến nào.
    status: SourceStatus
    result: StrategyResult | None
    #: Đề xuất còn trong hạn vào lệnh tại lúc hỏi. Chưa xét giá hiện tại hay cổng chặn.
    open: bool


class StrategyView(BaseModel):
    strategy: str = STRATEGY
    #: GĐ6 chưa chạy → luôn ``False``.
    validated: bool = False
    pairs: list[StrategyPair]
    history_days: int = HISTORY.days
    #: Đề xuất gần đây, mới → cũ, mỗi nến một dòng (bản tạo đầu tiên).
    history: list[TradeProposal]
    #: Quyết định mới nhất theo ``proposal_id``. Không có khóa = cổng duyệt chưa xét đề xuất đó.
    decisions: dict[str, DecisionNote]


def router(jobs: JobLogStore, decisions: DecisionStore, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api", tags=["strategy"])

    @r.get("/strategy", response_model=StrategyView)
    def strategy() -> StrategyView:
        now, pairs = clock(), []
        for s in SYMBOLS:
            raw = jobs.last_result(JOB, STRATEGY, s)
            got = StrategyResult.model_validate(raw) if raw else None
            status = got.status_at(now) if got else SourceStatus.MISSING
            pairs.append(StrategyPair(
                symbol=s, status=status, result=got, open=status is SourceStatus.HEALTHY
                and got.proposal is not None and now < got.proposal.expires_at))
        seen: dict[str, TradeProposal] = {}
        for row in jobs.results_between({JOB: STRATEGY}, since=now - HISTORY, until=now):
            if p := StrategyResult.model_validate(row.result).proposal:
                seen.setdefault(p.proposal_id, p)
        return StrategyView(
            pairs=pairs, history=sorted(seen.values(), key=lambda p: (p.bar_close, p.symbol),
                                        reverse=True),
            decisions={k: note(d) for k, d in decisions.latest(list(seen)).items()})

    return r
