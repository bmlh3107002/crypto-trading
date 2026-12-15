"""Contract cho các bản ghi vận hành chỉ-thêm (DB-02): Safety, Mode, audit, đăng nhập.

Nguồn: gold_trading@72b7dd2 ``contracts/safety.py`` (``SafetyTransition``),
``storage/repository.py`` (``AuditEntry`` — ở bot vàng là dataclass, ở đây là contract có kiểm
tra). Bỏ ``account_id``, ``approver`` (một người dùng — DEC-07). Thêm ``prev_*_id`` để xích
sự kiện chống ghi đồng thời.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, model_validator

from crypto_trading.common.enums import (
    AuditOutcome,
    LoginOutcome,
    SafetyState,
    TradingMode,
)
from crypto_trading.common.time import UtcDatetime
from crypto_trading.contracts.base import Contract

#: ID sinh bởi ``common.ids.new_id``: ``<tiền tố>_<32 hex>``.
RecordId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]{0,15}_[0-9a-f]{32}$")]
#: Mã lý do: chữ hoa, số, gạch dưới (vd. ``STARTUP_REQUIRES_REVIEW``).
ReasonCode = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")]
#: Nguồn kích hoạt: chữ thường, số, gạch dưới, gạch ngang (vd. ``startup``, ``dashboard``).
TriggerSource = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
#: Tác nhân: ``system``, ``user``, ``break-glass``... — chữ thường, không khoảng trắng.
Actor = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")]
#: Tên hành động audit dạng ``khối.việc`` (vd. ``mode.startup``).
Action = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$", max_length=64)]
#: Chuỗi mô tả tự do: không ký tự điều khiển (chống chèn dòng giả vào log).
Detail = Annotated[str, Field(max_length=512, pattern=r"^[^\x00-\x1f\x7f]*$")]


class SafetyTransition(Contract):
    """Một lần chuyển trạng thái Safety. ``prev_transition_id`` = sự kiện ngay trước (``None`` chỉ
    với sự kiện đầu tiên); DB đảm bảo mỗi sự kiện chỉ có **một** sự kiện nối tiếp."""

    transition_id: RecordId
    prev_transition_id: RecordId | None
    from_state: SafetyState
    to_state: SafetyState
    reason_code: ReasonCode
    trigger_source: TriggerSource
    actor: Actor
    at: UtcDatetime
    policy_version: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[\x21-\x7e]+$")]

    @model_validator(mode="after")
    def _real_change(self) -> SafetyTransition:
        if self.from_state is self.to_state:
            raise ValueError("chuyển Safety phải đổi trạng thái (from_state ≠ to_state)")
        if self.prev_transition_id == self.transition_id:
            raise ValueError("sự kiện không thể nối tiếp chính nó")
        return self


class ModeChange(Contract):
    """Một lần đổi chế độ chạy. Xích bằng ``prev_change_id`` như ``SafetyTransition``."""

    change_id: RecordId
    prev_change_id: RecordId | None
    from_mode: TradingMode
    to_mode: TradingMode
    reason_code: ReasonCode
    actor: Actor
    at: UtcDatetime

    @model_validator(mode="after")
    def _real_change(self) -> ModeChange:
        if self.from_mode is self.to_mode:
            raise ValueError("đổi mode phải đổi chế độ (from_mode ≠ to_mode)")
        if self.prev_change_id == self.change_id:
            raise ValueError("sự kiện không thể nối tiếp chính nó")
        return self


class AuditEntry(Contract):
    at: UtcDatetime
    actor: Actor
    action: Action
    outcome: AuditOutcome
    payload: dict[str, Any] = Field(default_factory=dict)
    detail: Detail | None = None


class LoginEvent(Contract):
    """Một lần đăng nhập Dashboard. Không bao giờ chứa mật khẩu hay băm mật khẩu."""

    at: UtcDatetime
    outcome: LoginOutcome
    client: Annotated[str, Field(max_length=64, pattern=r"^[0-9A-Za-z.:\[\]_-]*$")]
    reason_code: ReasonCode | None = None
