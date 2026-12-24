"""Từng lần khớp, SL đã chạm và luật lúc vào của lệnh người dùng tự đánh (MAN-06): chỉ thêm. Chỉ
PostgreSQL."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import String, and_, case, cast, func, select
from sqlalchemy.dialects.postgresql import insert

from crypto_trading.account.ledger import TRADING
from crypto_trading.account.parse import Fill, StopHit
from crypto_trading.account.trades import FROM_FILLS
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.common.time import ensure_utc
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import account_entries as e
from crypto_trading.storage.schema import account_fills as f
from crypto_trading.storage.schema import account_income as i
from crypto_trading.storage.schema import account_stops as s


@dataclass(frozen=True)
class Gap:
    """Sổ lãi lỗ có dòng của lần khớp này mà bảng lần khớp thì chưa."""
    symbol: str
    trade_id: str
    at: datetime


@dataclass(frozen=True)
class Entry:
    symbol: str
    side: Side
    #: Lần đọc đầu tiên thấy vị thế.
    seen_at: datetime
    detail: Mapping[str, Any]


class TradeStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def add(self, env: BinanceEnv, account: str, fills: Sequence[Fill],
            stops: Sequence[StopHit]) -> None:
        """Cả hai vào cùng lúc: lần khớp đã có mặt nghĩa là SL quanh nó cũng đã hỏi rồi."""
        head = {"env": env.value, "account": account}
        with self._engine.begin() as conn:
            for table, rows in ((f, fills), (s, stops)):
                if rows:
                    conn.execute(insert(table).on_conflict_do_nothing(),
                                 [head | vars(r) for r in rows])

    def add_entry(self, env: BinanceEnv, account: str, entry: Entry) -> None:
        with self._engine.begin() as conn:
            conn.execute(insert(e).on_conflict_do_nothing(), {
                "env": env.value, "account": account, "symbol": entry.symbol,
                "side": entry.side.value, "seen_at": entry.seen_at, "detail": dict(entry.detail)})

    def gaps(self, env: BinanceEnv, account: str, since: datetime) -> list[Gap]:
        """Cũ → mới."""
        q = select(i.c.symbol, i.c.trade_id, func.min(i.c.at).label("at")).where(
            i.c.env == env.value, i.c.account == account, i.c.at >= since,
            i.c.kind.in_(FROM_FILLS), i.c.trade_id != "",
            ~select(f.c.seq).where(and_(
                f.c.env == i.c.env, f.c.account == i.c.account, f.c.symbol == i.c.symbol,
                cast(f.c.fill_id, String) == i.c.trade_id)).exists(),
        ).group_by(i.c.symbol, i.c.trade_id).order_by("at", i.c.trade_id)
        with self._engine.connect() as conn:
            return [Gap(r.symbol, r.trade_id, ensure_utc(r.at)) for r in conn.execute(q)]

    def last_fill(self, env: BinanceEnv, account: str, symbol: str,
                  before: datetime) -> datetime | None:
        """Lần khớp mới nhất đã có, không sau ``before``."""
        q = select(func.max(f.c.at)).where(f.c.env == env.value, f.c.account == account,
                                           f.c.symbol == symbol, f.c.at <= before)
        with self._engine.connect() as conn:
            at = conn.scalar(q)
        return ensure_utc(at) if at is not None else None

    def assets(self, env: BinanceEnv, account: str, since: datetime) -> set[str]:
        """Các đồng có trong lãi lỗ, phí."""
        q = select(i.c.asset).distinct().where(
            i.c.env == env.value, i.c.account == account, i.c.at >= since, i.c.kind.in_(TRADING))
        with self._engine.connect() as conn:
            return set(conn.scalars(q))

    def net(self, env: BinanceEnv, account: str) -> dict[tuple[str, str], Any]:
        """Khối lượng còn lại theo các lần khớp đã có, theo (cặp, ``position_side``); mua là +."""
        total = func.sum(case((f.c.buy, f.c.qty), else_=-f.c.qty)).label("total")
        q = select(f.c.symbol, f.c.position_side, total).where(
            f.c.env == env.value, f.c.account == account).group_by(f.c.symbol, f.c.position_side)
        with self._engine.connect() as conn:
            return {(r.symbol, r.position_side): r.total for r in conn.execute(q)}

    def fills(self, env: BinanceEnv, account: str) -> list[Fill]:
        q = select(f).where(f.c.env == env.value, f.c.account == account) \
            .order_by(f.c.at, f.c.fill_id)
        with self._engine.connect() as conn:
            return [Fill(r.symbol, r.fill_id, r.order_id, r.buy, r.position_side, r.price, r.qty,
                         r.realized, ensure_utc(r.at)) for r in conn.execute(q)]

    def stops(self, env: BinanceEnv, account: str) -> list[StopHit]:
        q = select(s).where(s.c.env == env.value, s.c.account == account).order_by(s.c.at)
        with self._engine.connect() as conn:
            return [StopHit(r.symbol, r.algo_id, r.order_id, r.trigger, ensure_utc(r.at))
                    for r in conn.execute(q)]

    def entries(self, env: BinanceEnv) -> list[Entry]:
        """Của mọi khóa: đổi khóa API thì vẫn là các lệnh đó, và khớp bằng giờ nên không lẫn."""
        q = select(e).where(e.c.env == env.value).order_by(e.c.seen_at)
        with self._engine.connect() as conn:
            return [Entry(r.symbol, Side(r.side), ensure_utc(r.seen_at), r.detail)
                    for r in conn.execute(q)]
