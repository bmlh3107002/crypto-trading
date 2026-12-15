"""Quy tắc khôi phục khi khởi động (DB-03, case 0-C01, 0-C02).

Nguồn: gold_trading@72b7dd2 ``storage/repository.py`` (``restore_safety_state``, ``restore_mode``) +
``accounts/runtime.py`` (``_build``). Thay đổi so với bot vàng:

- Mode: khởi động **luôn ở PAPER**. Bot vàng chỉ hạ LIVE → PAPER (SHADOW giữ nguyên); ở đây SHADOW
  (và giá trị lạ / BACKTEST) cũng về PAPER — muốn SHADOW/LIVE phải bật lại có chủ đích.
- Giá trị mode lạ trong DB (không đọc được) → PAPER + audit, không ném lỗi làm backend chết.
- Lịch sử Safety không đọc được (sai contract) → **từ chối khởi động** (``StartupError``):
  không biết trạng thái thật (có thể đang HALTED) thì không được chạy.

Quy tắc Safety:
- Chưa có sự kiện → PAUSED (ngầm định, không ghi gì).
- ACTIVE → ghi sự kiện ACTIVE → PAUSED, lý do ``STARTUP_REQUIRES_REVIEW``: sau khởi động phải kiểm
  tra lại rồi mới mở lệnh.
- PAUSED, HALTED → giữ nguyên. Khởi động lại **không bao giờ** tự gỡ HALTED.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from crypto_trading.common.enums import AuditOutcome, SafetyState, TradingMode
from crypto_trading.common.ids import new_id
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.contracts.records import AuditEntry, ModeChange, SafetyTransition
from crypto_trading.storage.repository import INITIAL_SAFETY, SqlRepository

STARTUP_REVIEW = "STARTUP_REQUIRES_REVIEW"
STARTUP_RELOCK = "STARTUP_RELOCK"
STARTUP_POLICY = "startup-1"


class StartupError(RuntimeError):
    """Không xác định được trạng thái an toàn lúc khởi động → backend không được chạy."""


@dataclass(frozen=True)
class SafetyRestore:
    state: SafetyState
    downgrade_from: SafetyState | None  # khác None → phải ghi sự kiện hạ trạng thái


@dataclass(frozen=True)
class ModeRestore:
    mode: TradingMode
    relocked_from: str | None  # giá trị thô trước đó, khác None → phải ghi sự kiện + audit


@dataclass(frozen=True)
class StartupResult:
    safety: SafetyState
    mode: TradingMode


def restore_safety_state(last: SafetyTransition | None) -> SafetyRestore:
    if last is None:
        return SafetyRestore(INITIAL_SAFETY, None)
    if last.to_state is SafetyState.ACTIVE:
        return SafetyRestore(SafetyState.PAUSED, SafetyState.ACTIVE)
    return SafetyRestore(last.to_state, None)


def restore_mode(last_raw: str | None) -> ModeRestore:
    """Khởi động luôn ở PAPER. ``last_raw`` là chuỗi thô từ DB (có thể lạ, có thể ``"LIVE"``)."""
    if last_raw is None or last_raw == TradingMode.PAPER.value:
        return ModeRestore(TradingMode.PAPER, None)
    return ModeRestore(TradingMode.PAPER, str(last_raw))


def apply_startup(repo: SqlRepository, clock: Clock = utcnow) -> StartupResult:
    """Đọc trạng thái đã lưu, ghi các sự kiện hạ trạng thái cần thiết, trả trạng thái khởi động."""
    try:
        last = repo.last_safety()
    except ValidationError as e:
        raise StartupError(
            "Lịch sử Safety trong DB không đọc được — không xác định được trạng thái an toàn"
        ) from e

    sr = restore_safety_state(last)
    if sr.downgrade_from is not None and last is not None:
        repo.append_safety(
            SafetyTransition(
                transition_id=new_id("st"),
                prev_transition_id=last.transition_id,
                from_state=sr.downgrade_from,
                to_state=sr.state,
                reason_code=STARTUP_REVIEW,
                trigger_source="startup",
                actor="system",
                at=clock(),
                policy_version=STARTUP_POLICY,
            )
        )

    mr = restore_mode(repo.last_mode_raw())
    if mr.relocked_from is not None:
        now = clock()
        try:
            prev = repo.last_mode_change()
            known = TradingMode(mr.relocked_from)
        except (ValidationError, ValueError):
            prev, known = None, None
        if prev is not None and known is not None:
            repo.append_mode(
                ModeChange(
                    change_id=new_id("mc"),
                    prev_change_id=prev.change_id,
                    from_mode=known,
                    to_mode=mr.mode,
                    reason_code=STARTUP_RELOCK,
                    actor="system",
                    at=now,
                )
            )
        repo.append_audit(
            AuditEntry(
                at=now,
                actor="system",
                action="mode.startup",
                outcome=AuditOutcome.ACCEPTED,
                payload={"from": mr.relocked_from[:32], "to": mr.mode.value,
                         "recorded": known is not None},
                detail="Khởi động luôn ở PAPER; SHADOW/LIVE phải bật lại có chủ đích",
            )
        )
    return StartupResult(sr.state, mr.mode)
