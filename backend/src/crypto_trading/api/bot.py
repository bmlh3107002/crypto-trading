"""API phần Tiền giả của trang "Lệnh & vị thế" (EXE-06): xem, và lưu năm số của người dùng
(DEC-81). Bật, tạm dừng, dừng khẩn dùng chung ``/api/safety``. Không có đường nào đặt một lệnh
cụ thể."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, StrictInt

from crypto_trading.common.enums import AuditOutcome, SafetyState
from crypto_trading.common.time import Clock
from crypto_trading.contracts.demo_bot import BotSetup, BotView
from crypto_trading.contracts.demo_profile import DemoSettings
from crypto_trading.contracts.records import AuditEntry
from crypto_trading.execution.bot import DemoBot
from crypto_trading.storage.repository import SqlRepository, StaleStateError
from crypto_trading.strategy import drill

log = logging.getLogger("crypto_trading.bot")


class SaveDemo(DemoSettings):
    #: Phiên bản đang hiện trên màn hình khi bấm lưu; 0 = chưa có bản nào.
    after: Annotated[StrictInt, Field(ge=0)]


def router(repo: SqlRepository, bot: DemoBot | None, setup: BotSetup, safety, auth,
           clock: Clock) -> APIRouter:
    r = APIRouter(prefix="/api/bot", tags=["bot"])

    def audit(outcome: AuditOutcome, payload: dict) -> None:
        try:
            repo.append_audit(AuditEntry(at=clock(), actor="user", action="bot.profile",
                                         outcome=outcome, payload=payload))
        except Exception:  # bản đã lưu tự có người và giờ
            log.error("không ghi được audit hồ sơ bot", extra={"outcome": outcome.value})

    @r.get("", response_model=BotView)
    def view() -> BotView:
        if bot is None:
            state: SafetyState = safety()
            return BotView(setup=setup, safety=state, drills_needed=drill.NEEDED)
        return bot.view()

    @r.post("/profile", response_model=BotView)
    def save(body: SaveDemo, request: Request) -> BotView:
        if bot is None:
            raise HTTPException(409, "Bot tự đánh chưa được cài khóa sàn demo")
        if not auth.require_reauth(request):
            audit(AuditOutcome.REJECTED, {"reason": "REAUTH_REQUIRED"})
            raise HTTPException(403, "Phải nhập lại mật khẩu để đổi số của bot")
        new = DemoSettings(**body.model_dump(exclude={"after"}))
        last = bot.profile()
        if last and last.version == body.after and \
                new.model_dump().items() <= last.model_dump().items():
            audit(AuditOutcome.NOOP, {"version": last.version})
            return bot.view()
        try:
            saved = bot.profiles.save(new, after=body.after, at=clock(), actor="user")
        except StaleStateError:
            audit(AuditOutcome.REJECTED, {"reason": "STALE_VERSION", "after": body.after})
            raise HTTPException(409, "Số của bot vừa đổi ở nơi khác. Tải lại rồi thử lại") \
                from None
        audit(AuditOutcome.ACCEPTED, new.model_dump(mode="json") | {"version": saved.version})
        return bot.view()

    return r
