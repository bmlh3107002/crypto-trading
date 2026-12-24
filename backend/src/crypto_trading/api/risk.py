"""API năm số của tiền thật (RPF-02, DEC-87).

- Lưu phải vừa nhập lại mật khẩu (DEC-07), dùng một lần, kể cả khi chỉ đổi một số.
- Các số này để tính lệnh và cảnh báo, không gửi lệnh nào và không nới được luật của phần tự động.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt

from crypto_trading.common.enums import AuditOutcome
from crypto_trading.common.time import Clock
from crypto_trading.contracts.records import AuditEntry
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.storage.repository import SqlRepository, StaleStateError
from crypto_trading.storage.risk_profile import RiskProfileStore

log = logging.getLogger("crypto_trading.risk")


class SaveRisk(RiskSettings):
    #: Phiên bản đang hiện trên màn hình khi bấm lưu; 0 = chưa có bản nào.
    after: Annotated[StrictInt, Field(ge=0)]


class RiskView(BaseModel):
    #: ``None`` = chưa đặt → chưa tính được lệnh nào.
    profile: RiskProfile | None


def router(repo: SqlRepository, store: RiskProfileStore, auth, clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/risk", tags=["risk"])

    def view() -> RiskView:
        return RiskView(profile=next(iter(store.history(limit=1)), None))

    def audit(outcome: AuditOutcome, payload: dict) -> None:
        try:
            repo.append_audit(AuditEntry(at=clock(), actor="user", action="risk.save",
                                         outcome=outcome, payload=payload))
        except Exception:
            # Bản đã lưu tự có người và giờ. Báo lỗi ở đây sẽ nói sai là "chưa có hiệu lực".
            log.error("không ghi được audit hồ sơ rủi ro", extra={"outcome": outcome.value})

    @r.get("", response_model=RiskView)
    def get() -> RiskView:
        return view()

    @r.post("", response_model=RiskView)
    def save(body: SaveRisk, request: Request) -> RiskView:
        if not auth.require_reauth(request):
            audit(AuditOutcome.REJECTED, {"reason": "REAUTH_REQUIRED"})
            raise HTTPException(403, "Phải nhập lại mật khẩu để đổi hồ sơ rủi ro")
        new = RiskSettings(**body.model_dump(exclude={"after"}))
        last = next(iter(store.history(limit=1)), None)
        if last and last.version == body.after and new.model_dump().items() <= \
                last.model_dump().items():
            audit(AuditOutcome.NOOP, {"version": last.version})
            return view()
        try:
            saved = store.save(new, after=body.after, at=clock(), actor="user")
        except StaleStateError:
            audit(AuditOutcome.REJECTED, {"reason": "STALE_VERSION", "after": body.after})
            raise HTTPException(409, "Hồ sơ vừa đổi ở nơi khác — tải lại rồi thử lại") from None
        audit(AuditOutcome.ACCEPTED, new.model_dump(mode="json") | {"version": saved.version})
        return view()

    return r
