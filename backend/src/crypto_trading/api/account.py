"""API xem tài khoản người dùng (MAN-03, MAN-05). Chỉ đọc; không có đường sửa hay gửi lệnh."""

from __future__ import annotations

from fastapi import APIRouter

from crypto_trading.account.books import LedgerView, LossBooks
from crypto_trading.account.feed import AccountFeed, AccountStatus, AccountView
from crypto_trading.config.account import AccountSetup


def router(feed: AccountFeed | None, setup: AccountSetup, books: LossBooks | None) -> APIRouter:
    r = APIRouter(prefix="/api/account", tags=["account"])
    off = AccountStatus.OFF if setup is AccountSetup.OFF else AccountStatus.BAD_CONFIG

    @r.get("", response_model=AccountView)
    def view() -> AccountView:
        if feed is not None:
            return feed.view()
        return AccountView(setup=setup, status=off)

    @r.get("/ledger", response_model=LedgerView)
    def ledger() -> LedgerView:
        return books.view() if books is not None else LedgerView(status=off)

    return r
