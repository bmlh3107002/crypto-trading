"""API xem tài khoản người dùng (MAN-03, 05, 06). Chỉ đọc; không có đường sửa hay gửi lệnh."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from crypto_trading.account.books import LedgerView, LossBooks
from crypto_trading.account.feed import AccountFeed, AccountStatus, AccountView
from crypto_trading.account.review import PERIODS, CalendarView, Reviews, ReviewView
from crypto_trading.config.account import AccountSetup


def router(feed: AccountFeed | None, setup: AccountSetup, books: LossBooks | None,
           reviews: Reviews | None) -> APIRouter:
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

    @r.get("/review", response_model=ReviewView)
    def review(days: Annotated[int, Query()] = 30) -> ReviewView:
        if days not in PERIODS:
            raise HTTPException(422, "Chỉ xem được 7, 30 hoặc 90 ngày")
        return reviews.view(days) if reviews is not None else ReviewView(status=off)

    @r.get("/calendar", response_model=CalendarView)
    def calendar() -> CalendarView:
        return reviews.calendar() if reviews is not None else CalendarView(status=off)

    return r
