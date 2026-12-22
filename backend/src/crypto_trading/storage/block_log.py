"""Kho nhật ký chặn mở lệnh mới (FAST-07): chỉ thêm, đọc thành từng khoảng chặn."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import select

from crypto_trading.common.time import ensure_utc
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import entry_block_log

START, BLOCKED, CLEARED = "START", "BLOCKED", "CLEARED"


@dataclass(frozen=True)
class LogRow:
    log_id: str
    at: datetime
    kind: str
    reason: str | None = None
    symbol: str | None = None
    event: str | None = None
    until: datetime | None = None

    @property
    def key(self) -> tuple[Any, ...]:
        return self.reason, self.symbol, self.event, self.until


@dataclass(frozen=True)
class BlockSpan:
    """``ended_at`` = ``None``: đang chặn, hoặc (``interrupted``) backend dừng giữa chừng nên không
    biết hết lúc nào."""
    reason: str
    symbol: str | None
    event: str | None
    until: datetime | None
    started_at: datetime
    ended_at: datetime | None = None
    interrupted: bool = False


def spans(rows: Sequence[LogRow]) -> list[BlockSpan]:
    """Ghép dòng (cũ → mới) thành khoảng chặn, mới → cũ. ``CLEARED`` không thấy lúc bắt đầu (nằm
    ngoài đoạn đọc) → bỏ."""
    out: list[BlockSpan] = []
    opened: dict[tuple[Any, ...], int] = {}
    for r in rows:
        if r.kind == START:
            for i in opened.values():
                out[i] = replace(out[i], interrupted=True)
            opened.clear()
        elif r.kind == BLOCKED:
            opened[r.key] = len(out)
            out.append(BlockSpan(r.reason or "", r.symbol, r.event, r.until, r.at))
        elif (i := opened.pop(r.key, None)) is not None:
            out[i] = replace(out[i], ended_at=r.at)
    return out[::-1]


class BlockLogStore:
    #: Số dòng đọc lại để ghép khoảng (mỗi khoảng 2 dòng).
    READ = 1000

    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def write(self, rows: Sequence[LogRow]) -> None:
        """Ghi lại cùng ``log_id`` (lần trước không chắc đã xong) → bỏ qua."""
        ids = [r.log_id for r in rows]
        c = entry_block_log.c
        with self._engine.begin() as conn:
            have = set(conn.scalars(select(c.log_id).where(c.log_id.in_(ids))))
            new = [vars(r) for r in rows if r.log_id not in have]
            if new:
                conn.execute(entry_block_log.insert(), new)

    def rows(self, *, as_of: datetime, limit: int = READ) -> list[LogRow]:
        c = entry_block_log.c
        q = (select(entry_block_log).where(c.at <= ensure_utc(as_of))
             .order_by(c.seq.desc()).limit(limit))
        with self._engine.connect() as conn:
            got = conn.execute(q).all()
        return [LogRow(r.log_id, ensure_utc(r.at), r.kind, r.reason, r.symbol, r.event,
                       ensure_utc(r.until) if r.until else None) for r in reversed(got)]
