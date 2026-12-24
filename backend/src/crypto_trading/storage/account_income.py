"""Lịch sử số dư của tài khoản người dùng (MAN-05): chỉ thêm. Chỉ PostgreSQL."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from crypto_trading.account.parse import Income
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import ensure_utc
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import account_income as t


class IncomeStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def last_at(self, env: BinanceEnv, account: str) -> datetime | None:
        q = select(func.max(t.c.at)).where(t.c.env == env.value, t.c.account == account)
        with self._engine.connect() as conn:
            return conn.scalar(q)

    def add(self, env: BinanceEnv, account: str, rows: Sequence[Income]) -> None:
        """Dòng đã có thì bỏ qua: đọc lại một quãng bao nhiêu lần cũng không đếm trùng."""
        if not rows:
            return
        with self._engine.begin() as conn:
            conn.execute(insert(t).on_conflict_do_nothing(), [
                {"env": env.value, "account": account, "kind": r.kind, "tran_id": r.tran_id,
                 "symbol": r.symbol, "asset": r.asset, "amount": r.amount, "at": r.at,
                 "trade_id": r.trade_id} for r in rows])

    def rows(self, env: BinanceEnv, account: str, since: datetime) -> list[Income]:
        q = select(t).where(t.c.env == env.value, t.c.account == account, t.c.at >= since) \
            .order_by(t.c.at, t.c.seq)
        with self._engine.connect() as conn:
            return [Income(r.kind, r.tran_id, r.symbol, r.asset, r.amount, ensure_utc(r.at),
                           r.trade_id)
                    for r in conn.execute(q)]
