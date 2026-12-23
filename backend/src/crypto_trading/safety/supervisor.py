"""Safety Supervisor: ACTIVE / PAUSED / HALTED (SAF-01, đặc tả 08).

Nguồn: gold_trading@72b7dd2 ``safety/supervisor.py``. Khác bot vàng:

- **DB là nguồn sự thật duy nhất.** ``state`` và ``allows_new_orders()`` đọc DB mỗi lần (không giữ
  bản sao trong bộ nhớ có thể cũ). Nhờ vậy HALT ghi thẳng vào DB (CLI break-glass, tiến trình khác)
  có hiệu lực ngay, không chờ nhịp đồng bộ. Đọc DB lỗi → ``allows_new_orders()`` = ``False``.
- Ghi sự kiện **trước**, nối xích ``prev_transition_id``; tiến trình khác đã ghi trước →
  ``StaleStateError``, trạng thái không đổi, bên gọi đọc lại.
- Thoát HALTED cần **nhập lại mật khẩu** (``reauthenticated=True``, DEC-07) thay cho "người vận
  hành phê duyệt"; lần bị từ chối được ghi audit.

Quy tắc:
- ``resume`` khi đã chạm mức lỗ ngày / tuần: từ chối tới hết kỳ (``loss_lock``, LED-02).
- ``pause`` từ HALTED: không làm gì (không hạ mức nghiêm trọng).
- ``halt``, ``pause``, ``resume`` khi đã ở trạng thái đích: không ghi gì (idempotent).
- Safety không tạo tín hiệu giao dịch; thao tác bảo vệ (hủy lệnh chờ, đóng vị thế) luôn được phép.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from crypto_trading.common.enums import AuditOutcome, SafetyState
from crypto_trading.common.ids import new_id
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.contracts.records import AuditEntry, SafetyTransition
from crypto_trading.contracts.risk_ledger import LossLock
from crypto_trading.storage.repository import INITIAL_SAFETY, SqlRepository


class SafetyTransitionError(RuntimeError):
    """Chuyển trạng thái bị từ chối theo chính sách (vd. thoát HALTED chưa nhập lại mật khẩu)."""


class LossLockedError(SafetyTransitionError):
    """Đã chạm mức lỗ ngày / tuần: chưa hết kỳ thì không mở lại được, kể cả có mật khẩu (DEC-61)."""


class SafetySupervisor:
    def __init__(self, repo: SqlRepository, policy_version: str, *, clock: Clock = utcnow,
                 loss_lock: Callable[[], LossLock | None] = lambda: None) -> None:
        if not policy_version:
            raise ValueError("policy_version là bắt buộc")
        self._repo = repo
        self._policy_version = policy_version
        self._clock = clock
        self._loss_lock = loss_lock
        self._lock = threading.Lock()

    # --- đọc ----------------------------------------------------------------------------------

    def last(self) -> SafetyTransition | None:
        return self._repo.last_safety()

    @property
    def state(self) -> SafetyState:
        last = self.last()
        return last.to_state if last else INITIAL_SAFETY

    def allows_new_orders(self) -> bool:
        """Chỉ ``True`` khi DB xác nhận ACTIVE. Mọi lỗi đọc → ``False`` (mặc định an toàn)."""
        try:
            return self.state is SafetyState.ACTIVE
        except Exception:
            return False

    @staticmethod
    def allows_protective_actions() -> bool:
        # Hủy lệnh chờ, siết SL, đóng vị thế luôn được phép ở mọi trạng thái.
        return True

    # --- ghi ----------------------------------------------------------------------------------

    def pause(
        self, reason_code: str, *, trigger_source: str, actor: str
    ) -> SafetyTransition | None:
        with self._lock:
            last = self.last()
            if self._current(last) is SafetyState.HALTED:
                return None  # không hạ HALTED xuống PAUSED
            return self._transition(last, SafetyState.PAUSED, reason_code, trigger_source, actor)

    def halt(self, reason_code: str, *, trigger_source: str, actor: str) -> SafetyTransition | None:
        with self._lock:
            last = self.last()
            return self._transition(last, SafetyState.HALTED, reason_code, trigger_source, actor)

    def resume(
        self,
        reason_code: str,
        *,
        trigger_source: str,
        actor: str,
        reauthenticated: bool = False,
    ) -> SafetyTransition | None:
        with self._lock:
            last = self.last()
            if self._current(last) is SafetyState.HALTED and reauthenticated is not True:
                self._audit_rejected(actor, "safety.resume", "HALTED_REQUIRES_REAUTH")
                raise SafetyTransitionError("Thoát HALTED cần nhập lại mật khẩu")
            # Đọc sổ lỗi → lỗi ném ra, không mở.
            if self._current(last) is not SafetyState.ACTIVE and (lock := self._loss_lock()):
                self._audit_rejected(actor, "safety.resume", f"LOSS_LOCK_{lock.by}")
                raise LossLockedError(f"Đã chạm mức lỗ tối đa, mở lại được từ {lock.until}")
            return self._transition(last, SafetyState.ACTIVE, reason_code, trigger_source, actor)

    # --- nội bộ -------------------------------------------------------------------------------

    @staticmethod
    def _current(last: SafetyTransition | None) -> SafetyState:
        return last.to_state if last else INITIAL_SAFETY

    def _transition(
        self,
        last: SafetyTransition | None,
        to: SafetyState,
        reason_code: str,
        trigger_source: str,
        actor: str,
    ) -> SafetyTransition | None:
        current = self._current(last)
        if to is current:
            return None
        event = SafetyTransition(
            transition_id=new_id("st"),
            prev_transition_id=last.transition_id if last else None,
            from_state=current,
            to_state=to,
            reason_code=reason_code,
            trigger_source=trigger_source,
            actor=actor,
            at=self._clock(),
            policy_version=self._policy_version,
        )
        # Ghi trước; lỗi (kể cả StaleStateError) → ném ra, trạng thái (= DB) không đổi.
        self._repo.append_safety(event)
        return event

    def _audit_rejected(self, actor: str, action: str, reason: str) -> None:
        try:
            self._repo.append_audit(AuditEntry(
                at=self._clock(), actor=actor, action=action, outcome=AuditOutcome.REJECTED,
                payload={"reason": reason},
            ))
        except Exception:
            pass  # ghi audit lỗi không được làm đổi kết quả từ chối
