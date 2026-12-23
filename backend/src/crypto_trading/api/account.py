"""API xem tài khoản người dùng (MAN-03). Chỉ đọc; không có đường sửa hay gửi lệnh."""

from __future__ import annotations

from fastapi import APIRouter

from crypto_trading.account.feed import AccountFeed, AccountStatus, AccountView
from crypto_trading.config.account import AccountSetup


def router(feed: AccountFeed | None, setup: AccountSetup) -> APIRouter:
    r = APIRouter(prefix="/api/account", tags=["account"])

    @r.get("", response_model=AccountView)
    def view() -> AccountView:
        if feed is not None:
            return feed.view()
        return AccountView(setup=setup, status=AccountStatus.OFF if setup is AccountSetup.OFF
                           else AccountStatus.BAD_CONFIG)

    return r
