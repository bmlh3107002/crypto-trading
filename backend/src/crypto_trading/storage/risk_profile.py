"""Các phiên bản năm số của tiền thật (RPF-01) và của bot tiền giả (EXE-04): chỉ thêm, đánh số liền
nhau từ 1. Mỗi loại một bảng riêng."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Table, func, insert, select
from sqlalchemy.exc import IntegrityError

from crypto_trading.contracts.demo_profile import DemoProfile
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.storage.repository import SqlRepository, StaleStateError, _row
from crypto_trading.storage.schema import demo_profiles, risk_profiles


@dataclass(frozen=True)
class Book:
    """Một bộ hồ sơ + sổ. Vốn giả lập và tiền giả trên Testnet không bao giờ trộn vào nhau."""
    #: Cột ``mode`` của sổ rủi ro.
    mode: str
    profiles: Table
    model: type[Any]
    #: Sổ của phần tự động đọc hồ sơ đã kẹp theo luật cứng.
    capped: bool = False

    def for_bot(self, row: Any) -> Any:
        p = self.model.model_validate(row)
        return p.capped() if self.capped else p


PAPER = Book("PAPER", risk_profiles, RiskProfile, capped=True)
DEMO = Book("TESTNET", demo_profiles, DemoProfile)


class RiskProfileStore:
    def __init__(self, repo: SqlRepository, book: Book = PAPER) -> None:
        self._engine, self._table, self._model = repo.engine, book.profiles, book.model

    def history(self, limit: int = 20) -> list[Any]:
        """Mới → cũ; dòng đầu là bản đang dùng."""
        t = self._table
        q = select(t).order_by(t.c.version.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [self._model.model_validate(_row(r)) for r in conn.execute(q).mappings()]

    def save(self, s: Any, *, after: int, at: datetime, actor: str) -> Any:
        """Ghi bản ``after + 1``. ``after`` phải là bản cuối (0 = chưa có bản nào); không thì
        ``StaleStateError``, không ghi."""
        t = self._table
        new = self._model(**s.model_dump(), version=after + 1, at=at, actor=actor)
        try:
            with self._engine.begin() as conn:
                last = conn.scalar(select(func.max(t.c.version))) or 0
                if last != after:
                    raise StaleStateError(f"Hồ sơ rủi ro: bản cuối là {last}, không phải {after}")
                conn.execute(insert(t).values(**new.model_dump()))
        except IntegrityError as e:  # hai lần lưu cùng lúc: khóa chính chỉ nhận một
            raise StaleStateError("Hồ sơ rủi ro: vừa có bản khác") from e
        return new
