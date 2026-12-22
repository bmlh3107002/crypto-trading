"""API lịch sử chặn mở lệnh mới (FAST-07). Chỉ đọc. Lý do **đang** chặn: xem ``/api/status``."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from crypto_trading.common.time import Clock
from crypto_trading.storage.block_log import BlockLogStore, spans


class BlockSpanOut(BaseModel):
    """``ended_at`` = ``None``: đang chặn; nếu ``interrupted`` thì backend đã dừng giữa chừng, không
    biết hết lúc nào."""
    reason: str
    symbol: str | None
    event: str | None
    until: datetime | None
    started_at: datetime
    ended_at: datetime | None
    interrupted: bool


class BlockHistory(BaseModel):
    as_of: datetime
    spans: list[BlockSpanOut]


def router(store: BlockLogStore, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/blocks", tags=["blocks"])

    @r.get("/history", response_model=BlockHistory)
    def history(limit: Annotated[int, Query(ge=1, le=200)] = 20) -> BlockHistory:
        now = clock()
        return BlockHistory(as_of=now, spans=[BlockSpanOut(**vars(s))
                                              for s in spans(store.rows(as_of=now))[:limit]])

    return r
