"""Chương trình đối chiếu viết riêng cho MAN-05: đi **xuôi** thời gian qua từng dòng gốc của sàn,
bằng số nguyên (một phần trăm triệu USDT). Không dùng gì của ``account/ledger.py`` hay
``risk/budget.py``."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

UNIT = 10 ** 8
TRADES = {"REALIZED_PNL", "COMMISSION", "FUNDING_FEE", "SPECIAL_FUNDING_FEE", "INSURANCE_CLEAR",
          "DELIVERED_SETTELMENT", "POSITION_LIMIT_INCREASE_FEE", "OPTIONS_PREMIUM_FEE",
          "OPTIONS_SETTLE_PROFIT"}


def units(text: str) -> int:
    n = Decimal(text) * UNIT
    assert n == int(n)
    return int(n)


def midnight(now: datetime) -> datetime:
    return now - timedelta(hours=now.hour, minutes=now.minute, seconds=now.second,
                           microseconds=now.microsecond)


def monday(now: datetime) -> datetime:
    d = midnight(now)
    while d.strftime("%a") != "Mon":
        d -= timedelta(days=1)
    return d


def walk(raw: list[dict], opening: int, start: datetime, default: int,
         saved: list[tuple[datetime, int, int]]) -> dict[str, int | bool]:
    """``opening``: số dư trước dòng đầu tiên. ``saved``: (lúc lưu, vốn, mức lỗ), cũ → mới. Mức lỗ
    tính bằng phần trăm của phần trăm."""
    from_ms = int(start.timestamp() * 1000)
    wallet, base = opening, None
    traded_at = None
    pnl = worst = fees = funding = moved = shift = shift_low = 0
    seconds: dict[int, list[dict]] = {}
    for r in raw:
        seconds.setdefault(r["time"], []).append(r)
    for ms in sorted(seconds):
        if ms >= from_ms and base is None:
            base = wallet
        trade = move = 0
        for r in seconds[ms]:
            x = units(r["income"])
            wallet += x
            if r["incomeType"] in TRADES:
                trade += x
                if ms >= from_ms:
                    traded_at = traded_at or ms
                    fees += x if r["incomeType"] == "COMMISSION" else 0
                    funding += x if r["incomeType"] == "FUNDING_FEE" else 0
            else:
                move += x
        if ms < from_ms:
            continue
        moved += move
        if traded_at is None:
            base += move
        else:
            shift += move
            shift_low = min(shift_low, shift)
        pnl += trade
        worst = min(worst, pnl)
    base = wallet if base is None else base + shift_low
    share = default
    if saved:
        if traded_at is None:
            counted = saved[-1:]
        else:
            before = [s for s in saved if s[0].timestamp() * 1000 < traded_at]
            after = [s for s in saved if s[0].timestamp() * 1000 >= traded_at]
            counted = (before[-1:] or after[:1]) + after
        base = min([base, *(c for _, c, _ in counted)])
        share = min(p for _, _, p in counted)
    limit = max(0, base * share // 10_000)
    return {"base": base, "limit": limit, "percent": share * 10 ** 6, "realized": pnl,
            "fees": fees, "funding": funding,
            "worst": worst, "hit": worst < 0 and -worst >= limit, "moved": moved}
