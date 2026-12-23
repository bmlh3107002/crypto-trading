"""Kho quyết định của cổng duyệt (RSK-04): chỉ thêm."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Connection, insert, select

from crypto_trading.contracts.decision import Decision
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import trade_decisions


class DecisionStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    @staticmethod
    def add(conn: Connection, d: Decision) -> None:
        """Ghi trong transaction của bên gọi. Duyệt lần thứ hai cho một đề xuất → DB từ chối."""
        body = d.model_dump(mode="json")
        if d.rules is not None:
            body["rules"]["order_types"] = sorted(d.rules.order_types)
        conn.execute(insert(trade_decisions).values(
            decision_id=d.decision_id, mode=d.mode.value, proposal_id=d.proposal.proposal_id,
            strategy=d.proposal.strategy, symbol=d.proposal.symbol, outcome=d.outcome.value,
            at=d.at, body=body))

    def write(self, d: Decision) -> None:
        with self._engine.begin() as conn:
            self.add(conn, d)

    def latest(self, proposal_ids: Sequence[str]) -> dict[str, Decision]:
        """Quyết định ghi sau cùng của từng đề xuất."""
        c = trade_decisions.c
        last = (select(c.proposal_id, c.seq, c.body).where(c.proposal_id.in_(list(proposal_ids)))
                .order_by(c.seq))
        with self._engine.connect() as conn:
            found = {r.proposal_id: r.body for r in conn.execute(last)}
        return {k: Decision.model_validate(v) for k, v in found.items()}
