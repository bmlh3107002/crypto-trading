"""Các phiên bản hồ sơ rủi ro (RPF-01): chỉ thêm, đánh số liền nhau từ 1."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError

from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.storage.repository import SqlRepository, StaleStateError, _row
from crypto_trading.storage.schema import risk_profiles


class RiskProfileStore:
    def __init__(self, repo: SqlRepository) -> None:
        self._engine = repo.engine

    def history(self, limit: int = 20) -> list[RiskProfile]:
        """Mới → cũ; dòng đầu là bản đang dùng."""
        q = select(risk_profiles).order_by(risk_profiles.c.version.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [RiskProfile.model_validate(_row(r)) for r in conn.execute(q).mappings()]

    def save(self, s: RiskSettings, *, after: int, at: datetime, actor: str) -> RiskProfile:
        """Ghi bản ``after + 1``. ``after`` phải là bản cuối (0 = chưa có bản nào); không thì
        ``StaleStateError``, không ghi."""
        new = RiskProfile(**s.model_dump(), version=after + 1, at=at, actor=actor)
        try:
            with self._engine.begin() as conn:
                last = conn.scalar(select(func.max(risk_profiles.c.version))) or 0
                if last != after:
                    raise StaleStateError(f"Hồ sơ rủi ro: bản cuối là {last}, không phải {after}")
                conn.execute(insert(risk_profiles).values(**new.model_dump()))
        except IntegrityError as e:  # hai lần lưu cùng lúc: khóa chính chỉ nhận một
            raise StaleStateError("Hồ sơ rủi ro: vừa có bản khác") from e
        return new
