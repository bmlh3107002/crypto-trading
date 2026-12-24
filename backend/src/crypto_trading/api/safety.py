"""API Safety / kill switch (SAF-02; case 0-C24).

Nguồn: gold_trading@72b7dd2 ``api/accounts.py`` (``POST /api/accounts/{id}/safety``: lệnh
pause/halt/resume, audit ACCEPTED / NOOP / REJECTED). Bỏ tài khoản (một người dùng).

- ``POST /api/safety`` ``{"action": "HALT" | "PAUSE" | "RESUME"}``. Mã lý do cố định theo hành
  động (người dùng không gõ tự do → không có chỗ chèn chữ lạ vào sự kiện).
- **HALT không cần nhập lại mật khẩu** (dừng phải nhanh). Mở lại từ HALTED cần vừa gọi
  ``/api/auth/reauth`` (dùng một lần, 5 phút). Dừng khẩn thì bot tiền giả đóng lệnh nó đang giữ
  (DEC-83); lệnh thật người dùng tự đánh không ai đụng tới.
- Đã chạm mức lỗ ngày / tuần thì chưa hết kỳ không mở lại được (LED-02).
- Mọi lệnh ghi audit (actor ``user``); xung đột ghi đồng thời → 409, không ghi đè.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from crypto_trading.common.enums import AuditOutcome, SafetyState
from crypto_trading.common.time import Clock
from crypto_trading.contracts.records import AuditEntry, SafetyTransition
from crypto_trading.contracts.risk_ledger import LossLock
from crypto_trading.safety.supervisor import (
    LossLockedError,
    SafetySupervisor,
    SafetyTransitionError,
)
from crypto_trading.storage.repository import SqlRepository, StaleStateError
from crypto_trading.storage.risk_ledger import RiskLedger

REASONS = {"HALT": "KILL_SWITCH", "PAUSE": "USER_PAUSE", "RESUME": "USER_RESUME"}


class SafetyCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["HALT", "PAUSE", "RESUME"]


class SafetyView(BaseModel):
    state: SafetyState
    allows_new_orders: bool
    #: Đã chạm mức lỗ ngày / tuần: chưa tới ``until`` thì không mở lại được.
    loss_lock: LossLock | None
    history: list[SafetyTransition]


def router(repo: SqlRepository, safety: SafetySupervisor, ledger: RiskLedger, auth,
           clock: Clock, halted: Callable[[], None] | None = None) -> APIRouter:
    """``halted``: gọi ngay sau khi dừng khẩn, để bot tiền giả đóng lệnh liền."""
    r = APIRouter(prefix="/api/safety", tags=["safety"])

    def view() -> SafetyView:
        return SafetyView(state=safety.state, allows_new_orders=safety.allows_new_orders(),
                          loss_lock=ledger.loss_lock(),
                          history=repo.safety_history(limit=50))

    def audit(action: str, outcome: AuditOutcome, payload: dict) -> None:
        try:
            repo.append_audit(AuditEntry(at=clock(), actor="user", action=f"safety.{action}",
                                         outcome=outcome, payload=payload))
        except Exception:
            pass  # audit lỗi không đổi kết quả lệnh Safety (sự kiện Safety đã nằm trong DB)

    @r.get("", response_model=SafetyView)
    def get() -> SafetyView:
        return view()

    @r.post("", response_model=SafetyView)
    def command(cmd: SafetyCommand, request: Request) -> SafetyView:
        action = cmd.action.lower()
        reason = REASONS[cmd.action]
        kw = dict(trigger_source="dashboard", actor="user")
        try:
            if cmd.action == "HALT":
                event = safety.halt(reason, **kw)
                if halted is not None:
                    halted()
            elif cmd.action == "PAUSE":
                event = safety.pause(reason, **kw)
            else:
                # Chỉ tiêu thụ lần nhập lại mật khẩu khi thật sự cần (đang HALTED).
                reauth = safety.state is SafetyState.HALTED and auth.require_reauth(request)
                event = safety.resume(reason, reauthenticated=reauth, **kw)
        except LossLockedError as e:  # đã ghi audit; màn hình cũ → 409 để tải lại, thấy lý do
            raise HTTPException(409, str(e)) from None
        except SafetyTransitionError as e:
            # Supervisor đã ghi audit REJECTED (HALTED_REQUIRES_REAUTH).
            raise HTTPException(403, str(e)) from None
        except StaleStateError:
            audit(action, AuditOutcome.REJECTED, {"reason": "STALE_STATE"})
            raise HTTPException(409, "Trạng thái vừa đổi ở nơi khác — tải lại rồi thử lại") \
                from None
        audit(action, AuditOutcome.ACCEPTED if event else AuditOutcome.NOOP,
              {"reason_code": reason, "to": safety.state.value})
        return view()

    return r
