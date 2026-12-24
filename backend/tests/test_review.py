"""MAN-06: nhìn lại lệnh tự đánh. Bảng case: ``docs/giai-doan/CL-canh-lenh.md``."""

from __future__ import annotations

import json
import logging
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from fractions import Fraction as F
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from crypto_trading.account import entries as entries_mod
from crypto_trading.account import fills as fills_mod
from crypto_trading.account import parse
from crypto_trading.account.books import LossBooks
from crypto_trading.account.entries import EntrySources, EntryWatch
from crypto_trading.account.feed import AccountStatus as St
from crypto_trading.account.parse import BadData
from crypto_trading.account.review import (
    ENOUGH,
    CalendarView,
    History,
    Reviews,
    ReviewView,
    review,
    trades_of,
)
from crypto_trading.account.trades import group, share_out
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, EconomicEvent, Side
from crypto_trading.config.account import AccountSetup
from crypto_trading.contracts.account import (
    AccountPosition,
    AccountSnapshot,
    ExitKind,
    ExitOrder,
    Protection,
)
from crypto_trading.contracts.risk_profile import RiskProfile
from crypto_trading.risk import policy
from crypto_trading.risk.budget import day_start
from crypto_trading.safety.entry_gate import BlockReason, EntryBlock
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.account_trades import Entry, Gap, TradeStore
from crypto_trading.storage.repository import SqlRepository
from tests import trades_oracle as oracle
from tests.account_exchange import Exchange, algo, income
from tests.test_alerts import cfg, db  # noqa: F401
from tests.test_auth import URL, login

MAIN, TEST = BinanceEnv.MAINNET, BinanceEnv.TESTNET
LONG, SHORT = Side.LONG, Side.SHORT
#: Thứ Năm, 12 giờ trưa VN.
NOW = datetime(2026, 12, 24, 5, 0, tzinfo=UTC)
TODAY = datetime(2026, 12, 24, tzinfo=UTC)
SEC, MIN, H, DAY = (timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1),
                    timedelta(days=1))
OLD = datetime(2026, 1, 1, tzinfo=UTC)


def history(x: Exchange, prices=None, entries=()) -> History:
    """Đọc thẳng dòng gốc của sàn giả, không qua luồng đọc."""
    return History(
        [parse.income(r) for r in x.incomes], [parse.fill(r, r["symbol"]) for r in x.trades],
        [h for r in x.old_algos if (h := parse.stop_hit(r, r["symbol"])) is not None],
        list(entries), {k: D(v) for k, v in (prices or {}).items()})


def look(x: Exchange, days=30, odd=(), **over):
    return review(history(x, **over), env=TEST, days=days, now=x.now, read_at=x.now, odd=odd)


def market(at=NOW - 2 * DAY) -> Exchange:
    x = Exchange()
    x.now = at
    return x


# --- gộp thành lệnh (CL-C61 … CL-C66) -------------------------------------------------------------


def test_no_trades_at_all():
    r = look(market())
    assert (r.closed, r.wins, r.losses, r.result, r.booked, r.trades) == (0, 0, 0, 0, 0, ())
    assert r.slips is None and r.rules == () and not r.enough and r.need == ENOUGH


def test_one_trade_in_many_fills():
    """Vào ba lần, ra hai lần, trong đó có hai lần khớp cùng một lúc: vẫn là một lệnh."""
    x = market()
    opened = x.now
    x.deal("0.1", "1000")
    x.deal("0.1", "1010")
    x.later(60)
    x.deal("0.2", "1030")
    x.later(3600)
    x.deal("-0.3", "1050")
    x.later(60)
    x.deal("-0.1", "1000")
    (t,) = look(x).trades
    assert (t.symbol, t.side, t.opened_at, t.closed_at) == ("ETHUSDT", LONG, opened, x.now)
    # Vào: (100 + 101 + 206) / 0,4 = 1017,5. Ra: (315 + 100) / 0,4 = 1037,5. Lãi 20 × 0,4 = 8.
    assert (t.qty, t.entry, t.exit) == (D("0.4"), D("1017.5"), D("1037.5"))
    fees = -(D(407) + D(415)) * D("0.0005")
    assert (t.fees, t.result) == (fees, 8 + fees)


def test_a_short_that_loses():
    x = market()
    x.deal("-2", "100", fee="0")
    x.later(60)
    x.deal("2", "103", fee="0")
    r = look(x)
    assert (r.closed, r.wins, r.losses, r.result) == (1, 0, 1, -6) and r.trades[0].side is SHORT


def test_a_trade_kept_for_days_counts_on_the_day_it_closes():
    x = market(TODAY - 10 * DAY + H)
    x.deal("1", "100")  # phí 0,05
    for _ in range(3):
        x.later(8 * 3600)
        x.pay("-0.01", "FUNDING_FEE")
    x.now = TODAY - 3 * DAY
    x.deal("-1", "110")  # phí 0,055
    x.now = NOW
    r = look(x, days=7)
    assert (r.closed, r.result, r.fees, r.funding) == (1, D("9.865"), D("-0.105"), D("-0.03"))
    # Sổ lãi lỗ tính theo ngày: phần phí và funding trước kỳ không nằm trong 7 ngày này.
    assert r.booked == D("9.945")
    x.now = NOW + 4 * DAY  # ngày đóng ra khỏi kỳ
    assert look(x, days=7).closed == 0 and look(x, days=30).closed == 1


@pytest.mark.parametrize("closed_at, days, counted", [
    (TODAY - 6 * DAY, 7, 1), (TODAY - 6 * DAY - SEC, 7, 0), (TODAY - 29 * DAY, 30, 1),
    (TODAY - 29 * DAY - SEC, 30, 0)])
def test_period_starts_at_midnight_utc(closed_at, days, counted):
    x = market(closed_at - H)
    x.deal("1", "100")
    x.now = closed_at
    x.deal("-1", "110")
    x.now = NOW
    r = look(x, days=days)
    assert (r.closed, r.start) == (counted, TODAY - (days - 1) * DAY)


def test_one_fill_that_turns_the_position_around():
    x = market()
    x.deal("1", "100", fee="0.001")
    x.later(60)
    x.deal("-3", "110", fee="0.001")  # đóng 1 mua, mở 2 bán; phí 0,33 chia 1 : 2
    x.later(60)
    x.deal("2", "105", fee="0")
    b, a = look(x).trades
    assert (a.side, a.qty, a.exit, a.fees, a.result) == (LONG, 1, 110, D("-0.21"), D("9.79"))
    assert (b.side, b.qty, b.entry, b.fees, b.result) == (SHORT, 2, 110, D("-0.22"), D("9.78"))
    assert a.closed_at == b.opened_at


def test_closing_at_the_entry_price_still_closes():
    """Sàn không tính lãi lỗ ở lần đóng này, cả khi giá vào trung bình là số lẻ vô hạn."""
    x = market()
    x.deal("1", "100", fee="0")
    x.deal("2", "101", fee="0")
    x.later(60)
    x.deal("-3", "100.66666667", fee="0", realizedPnl="0")
    x.incomes.clear()
    r = look(x)
    assert (r.closed, r.partial, r.wins, r.losses) == (1, 0, 0, 0)


def test_both_directions_at_once():
    x = market()
    x.deal("1", "100", side="LONG", fee="0")
    x.later(60)
    x.deal("-2", "101", side="SHORT", fee="0")
    x.later(60)
    x.pay("-0.5", "FUNDING_FEE")  # không biết của chiều nào
    x.deal("-1", "105", side="LONG", fee="0")
    x.later(60)
    x.pay("-0.25", "FUNDING_FEE")  # chỉ còn một chiều
    x.deal("2", "100", side="SHORT", fee="0")
    r = look(x)
    short, long = r.trades
    assert (long.side, long.result, short.side, short.result) == (LONG, 5, SHORT, D("1.75"))
    assert r.booked == D("6.25") and r.result == D("6.75")


def test_pairs_do_not_mix():
    x = market()
    x.deal("1", "100", fee="0")
    x.deal("-1", "50", "SOLUSDT", fee="0")
    x.later(60)
    x.deal("-1", "101", fee="0")
    r = look(x)
    assert [(t.symbol, t.closed_at is None) for t in r.trades] == [
        ("SOLUSDT", True), ("ETHUSDT", False)]
    assert r.closed == 1 and r.trades[0].exit is None


# --- thiếu lần khớp thì không tính (CL-C66) -------------------------------------------------------


@pytest.mark.parametrize("lost", range(4))
def test_a_trade_with_a_missing_fill_is_not_counted(lost):
    """Mất lần nào trong bốn lần cũng không ra số sai; lệnh sau đó vẫn đúng."""
    x = market()
    for amt, price in (("1", "100"), ("1", "110"), ("-0.5", "120"), ("-1.5", "130")):
        x.later(60)
        x.deal(amt, price, fee="0")
    x.later(600)
    x.deal("-1", "200", fee="0")
    x.later(60)
    x.deal("1", "190", fee="0")
    del x.trades[lost]
    r = look(x)
    assert (r.closed, r.result, len(r.trades)) == (1, 10, 1) and r.partial >= 1
    assert r.booked == 55  # sổ lãi lỗ vẫn đủ: 7,5 + 37,5 + 10


def test_position_opened_before_the_history():
    x = market()
    x.deal("3", "100", fee="0")
    x.later(60)
    x.deal("1", "120", fee="0")
    x.later(60)
    x.deal("-4", "130", fee="0")
    del x.trades[0]
    r = look(x)
    # Trông như mua 1 rồi bán 4: không được thành "đảo chiều sang bán 3".
    assert r.closed == 0 and r.partial == 1
    x.later(60)
    x.deal("1", "150", fee="0")
    x.later(60)
    x.deal("-1", "160", fee="0")
    r = look(x)
    assert (r.closed, r.result) == (1, 10)


def test_liquidation_fee_belongs_to_the_trade_just_closed():
    x = market()
    x.deal("1", "100", fee="0")
    x.later(60)
    x.deal("-1", "91", fee="0")
    x.later(5)
    x.pay("-1.5", "INSURANCE_CLEAR")
    x.later(56)
    x.pay("-0.1", "INSURANCE_CLEAR")  # trễ quá một phút: không đoán
    r = look(x)
    assert (r.trades[0].result, r.booked) == (D("-10.5"), D("-10.6"))


def test_money_moves_are_not_results():
    x = market()
    x.deal("1", "100", fee="0")
    x.pay("500", "TRANSFER", symbol="")
    x.pay("3", "COMMISSION_REBATE")
    x.later(60)
    x.deal("-1", "101", fee="0")
    r = look(x)
    assert (r.result, r.booked) == (1, 1)


def test_fee_in_another_coin():
    x = market()
    x.deal("1", "100", fee="0.0001", fee_asset="BNB")  # 0,01 BNB
    x.later(60)
    x.deal("-1", "110", fee="0")
    t = look(x, prices={"BNB": "600"}).trades[0]
    assert (t.fees, t.result, t.unpriced) == (-6, 4, False)
    t = look(x).trades[0]
    assert (t.fees, t.result, t.unpriced) == (0, 10, True)


def bare(amt, price, qty_after=None, at=NOW - DAY, n=1, realized="0", side="BOTH"):
    """Một lần khớp dựng thẳng, để đặt được con số đúng ngay ranh giới."""
    q = D(amt)
    return parse.Fill("ETHUSDT", n, 5000 + n, q > 0, side, D(price), abs(q), D(realized), at)


@pytest.mark.parametrize("price, qty, said, whole", [
    # Lãi thật 10; cho lệch tới 0,01.
    ("110", "1", "10.01", True), ("110", "1", "9.99", True),
    ("110", "1", "10.010001", False), ("110", "1", "9.989999", False),
    # Bán 10 cái giá 20.000: cho lệch tới một phần triệu của 200.000 = 0,2.
    ("20000", "10", "199000.2", True), ("20000", "10", "199000.2001", False)])
def test_how_far_the_exchange_may_disagree(price, qty, said, whole):
    g = group([bare(qty, "100"), bare("-" + qty, price, n=2, realized=said)])
    assert [t.whole for t in g.trades] == [whole]


@pytest.mark.parametrize("qty", ["1.5", "2"])
def test_closing_more_than_we_know_with_two_directions(qty):
    """Hai chiều thì không có đảo chiều: đóng nhiều hơn đang giữ là thiếu lần khớp ở trước."""
    g = group([bare("1", "100", side="LONG"),
               bare("-" + qty, "101", n=2, realized="1", side="LONG")])
    (t,) = g.trades
    assert (t.whole, t.side, t.sold) == (False, LONG, D(qty)) and t.closed_at is not None


def paid_at(x: Exchange, at: datetime, kind="FUNDING_FEE", amount="-1", **over) -> None:
    x.pay(amount, kind, at=at, **over)


def test_money_rows_at_the_very_edges():
    x = market()
    opened = x.now
    x.deal("1", "100", fee="0")
    x.later(60)
    x.deal("-1", "101", fee="0")
    closed = x.now
    x.later(600)
    for at in (opened, closed, closed + MIN):
        paid_at(x, at)
    paid_at(x, opened - SEC, amount="-8")
    paid_at(x, closed + MIN + SEC, amount="-16")
    r = look(x)
    assert (r.trades[0].funding, r.trades[0].result, r.booked) == (-3, -2, -26)


def test_late_row_goes_to_the_trade_closed_last():
    x = market()
    for _ in range(2):  # hai lệnh đóng cách nhau 20 giây
        x.deal("1", "100", fee="0")
        x.later(10)
        x.deal("-1", "101", fee="0")
        x.later(10)
    paid_at(x, x.now)
    b, a = look(x).trades
    assert (a.funding, b.funding) == (0, -1)


def test_rows_are_matched_by_fill_or_by_time():
    x = market()
    x.deal("1", "100", fee="0")
    x.later(60)
    x.pay("-0.5", "COMMISSION", symbol="ETHUSDT", tradeId="")  # phí không có mã lần khớp
    x.pay("-0.25", "FUNDING_FEE", tradeId="123")  # funding có mã lạ
    t = look(x).trades[0]
    assert (t.fees, t.funding, t.result) == (D("-0.5"), D("-0.25"), D("-0.75"))


def test_splitting_a_fee_loses_nothing():
    x = market()
    x.deal("1", "100", fee="0")
    x.later(60)
    n = x.deal("-2", "100", fee="0")
    x.pay("-0.00000001", "COMMISSION", symbol="ETHUSDT", tradeId=str(n))
    rows = look(x).trades
    assert sum(t.fees for t in rows) == look(x).booked == D("-0.00000001")


# --- đối chiếu với chương trình viết riêng --------------------------------------------------------


def play(rng: random.Random, steps: int) -> Exchange:
    """Một tài khoản đánh ngẫu nhiên: nhiều cặp, nhồi, đóng dần, đảo chiều, funding, phí BNB."""
    x = market(TODAY - 60 * DAY)
    hedge = rng.random() < 0.3
    for _ in range(steps):
        x.later(rng.choice((0, 0, 0.5, 7, 60, 3600, 40000)))
        s = rng.choice(("ETHUSDT", "BTCUSDT", "SOLUSDT"))
        if rng.random() < 0.15 and not hedge:
            if any(r["symbol"] == s for r in x.risks) and x.trades[-1]["symbol"] != s:
                x.later(1)
                x.pay(str(D(rng.randint(-900, 900)) / 1000), "FUNDING_FEE", symbol=s)
                x.later(1)
            continue
        if rng.random() < 0.05:
            x.pay(str(rng.randint(-50, 50)), "TRANSFER", symbol="")
            continue
        side = rng.choice(("LONG", "SHORT")) if hedge else "BOTH"
        old = next((D(r["positionAmt"]) for r in x.risks
                    if (r["symbol"], r["positionSide"]) == (s, side)), D(0))
        q = D(rng.randint(1, 40)) / 10 * rng.choice((1, -1))
        if old and rng.random() < 0.35:
            q = -old
        if side == "LONG" and old + q < 0 or side == "SHORT" and old + q > 0:
            continue
        if side != "BOTH" and old + q == 0 == old:
            continue
        x.deal(str(q), str(D(rng.randint(5000, 15000)) / 100), s, side=side,
               fee_asset=rng.choice(("USDT", "USDT", "BNB")))
    return x


def ms(at: datetime) -> int:
    return round(at.timestamp() * 1000)


def test_many_random_accounts_match_the_oracle():
    flips = many = still = 0
    for seed in range(250):
        x = play(random.Random(seed), 60)
        mine = trades_of(history(x, {"BNB": "612.5"}))
        want = oracle.trades(x.trades, x.incomes, {"BNB": "612.5"})
        got = sorted(((ms(t.opened_at), t) for t in mine), key=lambda p: (
            p[0], p[1].symbol, p[1].side is LONG,
            ms(p[1].closed_at) if p[1].closed_at else 1 << 62, p[1].qty))
        assert len(got) == len(want), seed
        for (start, t), o in zip(got, want, strict=True):
            assert (t.symbol, t.side is LONG, start, t.whole) == (o["symbol"], o["up"], o["start"],
                                                                 True), seed
            assert (t.closed_at is None) == (o["end"] is None)
            assert F(t.qty) == o["qty"] and abs(F(t.entry) - o["entry"]) < F(1, 10**9)
            assert (t.exit is None) == (o["exit"] is None)
            assert t.exit is None or abs(F(t.exit) - o["exit"]) < F(1, 10**9)
            for a in ("fees", "funding", "result"):
                assert abs(F(getattr(t, a)) - o[a]) < F(1, 10**6), (seed, a)
            many += len(t.exits) > 1
            still += t.closed_at is None
        flips += len({t["start"] for t in want} & {t["end"] for t in want})
        g = group(history(x).fills)
        alone = share_out(g, history(x).rows, {"BNB": D("612.5")})
        assert abs(F(sum((t.result for t in g.trades), alone))
                   - oracle.booked(x.incomes, {"BNB": "612.5"})) < F(1, 10**6)
    assert flips > 100 and many > 100 and still > 100  # có gặp đủ loại


def test_any_lost_fill_never_gives_a_wrong_number():
    """Bỏ một lần khớp bất kỳ: lệnh nào còn được tính thì phải đúng y như khi đủ."""
    left_out = kept = 0
    for seed in range(300):
        rng = random.Random(seed)
        x = play(rng, 30)
        if len(x.trades) < 4:
            continue
        true = [(t.symbol, t.side, t.opened_at, t.closed_at, t.qty, t.result)
                for t in trades_of(history(x))]
        del x.trades[rng.randrange(len(x.trades))]
        for t in trades_of(history(x)):
            if t.closed_at is None:
                continue
            if t.whole:
                assert (t.symbol, t.side, t.opened_at, t.closed_at, t.qty, t.result) in true, seed
                kept += 1
            left_out += not t.whole
    assert left_out > 50 and kept > 500


# --- trượt giá của SL (CL-C67) --------------------------------------------------------------------


def test_stop_slippage_both_ways():
    x = market()
    x.deal("1", "100", fee="0")
    x.later(60)
    x.stop_hit("95", "-1", "94.81")  # mua: khớp thấp hơn là xấu, 0,2 %
    x.later(60)
    x.deal("-1", "100", fee="0")
    x.later(60)
    x.stop_hit("104", "1", "103.896")  # bán: khớp thấp hơn là tốt, 0,1 %
    r = look(x)
    b, a = r.trades
    assert (a.stops[0].trigger, a.stops[0].price, a.stops[0].slip) == (95, D("94.81"), D("0.2"))
    assert b.stops[0].slip == D("-0.1")
    assert (r.slips.count, r.slips.mean, r.slips.worst, r.slips.over) == (2, D("0.05"), D("0.2"), 1)
    assert r.assumed_slip == D("0.1") == policy.COSTS.stop_slippage * 100


def test_stop_filled_in_pieces_uses_the_mean_price():
    x = market()
    x.deal("4", "100", fee="0")
    x.later(60)
    x.stop_hit("95", "-1", "95")
    x.deal("-3", "94.24", fee="0", order_id=29000000000)
    (s,) = look(x).trades[0].stops
    assert (s.price, s.slip) == (D("94.43"), D("0.6"))


def test_exactly_the_assumed_slippage_is_not_over():
    x = market()
    x.deal("1", "100", fee="0")
    x.stop_hit("95", "-1", "94.905")
    assert look(x).slips.over == 0


@pytest.mark.parametrize("over", [
    {"orderType": "TAKE_PROFIT_MARKET"}, {"orderType": "TRAILING_STOP_MARKET"},
    {"actualOrderId": ""}, {"actualOrderId": None}, {"actualOrderId": "999"}])
def test_other_exits_have_no_slippage(over):
    x = market()
    x.deal("1", "100", fee="0")
    x.stop_hit("95", "-1", "94", **over)
    r = look(x)
    assert r.closed == 1 and r.slips is None and r.trades[0].stops == ()


def test_stop_of_an_uncounted_trade_is_left_out():
    x = market()
    x.deal("1", "100", fee="0")
    x.deal("1", "100", fee="0")
    x.stop_hit("95", "-2", "94")
    del x.trades[0]
    r = look(x)
    assert r.slips is None and r.partial == 1


# --- thống kê -------------------------------------------------------------------------------------


def rounds(x: Exchange, n: int, price="101", fee="0") -> Exchange:
    for _ in range(n):
        x.deal("1", "100", fee=fee)
        x.later(120)
        x.deal("-1", price, fee=fee)
        x.later(120)
    return x


def test_enough_needs_thirty_trades():
    x = rounds(market(), ENOUGH - 1)
    assert not look(x).enough
    assert look(rounds(x, 1)).enough and ENOUGH == 30


def test_long_list_is_cut_but_the_numbers_are_not(monkeypatch):
    monkeypatch.setattr("crypto_trading.account.review.SHOWN", 5)
    x = rounds(market(), 8)
    x.deal("1", "100", fee="0")
    r = look(x)
    assert (r.closed, r.result, len(r.trades), r.more) == (8, 8, 5, 4)
    assert r.trades[0].closed_at is None and r.trades[1].closed_at > r.trades[2].closed_at


def entry(at, *broken, unknown=(), settled=True, share="1.5", side=LONG, symbol="ETHUSDT"):
    return Entry(symbol, side, at, {"broken": list(broken), "unknown": list(unknown),
                                    "settled": settled, "share": share})


def test_rule_counts():
    x, seen = market(), []
    for broken, price in ((("NO_STOP", "OVER_RISK"), "90"), (("NO_STOP",), "105"), ((), "103")):
        seen.append(entry(x.now + 5 * SEC, *broken))
        rounds(x, 1, price)
    rounds(x, 1, "200")  # bot không thấy lúc vào
    r = look(x, entries=seen)
    assert (r.closed, r.judged, r.broke) == (4, 3, 2)
    assert [(c.code, c.trades, c.result) for c in r.rules] == [
        ("NO_STOP", 2, -5), ("OVER_RISK", 1, -10)]
    assert r.trades[0].rules is None and r.trades[1].rules.broken == ()
    assert r.trades[3].rules.share == D("1.5")


@pytest.mark.parametrize("after, found", [(-6, False), (-5, True), (0, True), (90, True),
                                          (91, False)])
def test_entry_record_is_matched_by_time(after, found):
    x = market()
    at = x.now
    rounds(x, 1)
    e = entry(at + after * SEC, "FUNDING_HIGH")
    assert (look(x, entries=[e]).judged == 1) is found
    assert look(x, entries=[entry(at, side=SHORT), entry(at, symbol="BTCUSDT")]).judged == 0


def test_reopened_in_the_first_minute_does_not_inherit_the_verdict():
    """Mở, đóng, mở lại trong một phút: phần xét ở phút thứ nhất là của lệnh sau."""
    x = market()
    at = x.now
    x.deal("1", "100", fee="0")
    x.later(20)
    x.deal("-1", "101", fee="0")
    x.later(2)
    x.deal("1", "100", fee="0")
    e = entry(at + 5 * SEC, "NO_STOP", "CALENDAR_HIGH", unknown=("RISK", "LEDGER"))
    second, first = look(x, entries=[e]).trades
    assert second.rules is None
    assert (first.rules.broken, first.rules.unknown, first.rules.settled, first.rules.share) == (
        ("CALENDAR_HIGH",), ("LEDGER",), False, None)


def test_open_trade_of_an_uncertain_pair_is_not_listed():
    x = market()
    x.deal("1", "100")
    x.deal("1", "100", "BTCUSDT")
    r = look(x, odd=("ETHUSDT",))
    assert r.odd == ("ETHUSDT",) and [t.symbol for t in r.trades] == ["BTCUSDT"]
    gap = Gap("BTCUSDT", "1", NOW)
    r = review(history(x), env=TEST, days=7, now=x.now, read_at=None, gaps=[gap])
    assert r.missing == 1 and [t.symbol for t in r.trades] == ["ETHUSDT"]


def test_record_belongs_to_the_last_of_two_quick_trades():
    x = market()
    x.deal("1", "100", fee="0")
    x.later(20)
    x.deal("-1", "101", fee="0")
    x.later(5)
    x.deal("1", "100", fee="0")
    e = entry(x.now + 5 * SEC, "NO_STOP")
    second, first = look(x, entries=[e]).trades
    assert first.rules is None and second.rules.broken == ("NO_STOP",)


@pytest.mark.parametrize("lasted, settled", [(59, False), (60, True)])
def test_a_trade_that_lasts_exactly_a_minute(lasted, settled):
    x = market()
    e = entry(x.now, "NO_STOP")
    x.deal("1", "100", fee="0")
    x.later(lasted)
    x.deal("-1", "101", fee="0")
    (t,) = look(x, entries=[e]).trades
    assert (t.rules.settled, t.rules.broken) == (settled, ("NO_STOP",) if settled else ())


def test_period_edges_and_small_results():
    x = market(TODAY)
    x.deal("1", "100", fee="0")
    x.pay("-0.1", "FUNDING_FEE")  # đúng 0 giờ UTC là của ngày mới
    x.pay("-0.2", "FUNDING_FEE", at=TODAY - timedelta(milliseconds=1))
    x.later(60)
    x.deal("-1", "100.6", fee="0")  # lãi 0,5
    x.later(60)
    x.deal("1", "100", fee="0")
    x.later(60)
    x.deal("-1", "99.5", fee="0")
    r = look(x, days=1)
    assert (r.wins, r.losses, r.result, r.booked, r.more) == (1, 1, 0, 0, 0)


def test_open_trades_come_first_then_the_latest_closed():
    x = market()
    x.deal("1", "100", "SOLUSDT", fee="0")  # mở trước hết và còn mở
    x.later(60)
    x.deal("1", "100", "BTCUSDT", fee="0")
    x.later(60)
    rounds(x, 1)
    x.deal("-1", "101", "BTCUSDT", fee="0")
    x.later(60)
    x.deal("1", "100", "XRPUSDT", fee="0")
    assert [t.symbol for t in look(x).trades] == ["XRPUSDT", "SOLUSDT", "BTCUSDT", "ETHUSDT"]


def test_over_counts_only_the_worse_ones():
    x = market()
    for price in ("94.9", "94", "95"):
        x.deal("1", "100", fee="0")
        x.stop_hit("95", "-1", price)
        x.later(60)
    assert (look(x).slips.count, look(x).slips.over) == (3, 2)


# --- dòng lạ từ sàn -------------------------------------------------------------------------------


GOOD_FILL = {"symbol": "ETHUSDT", "id": 5, "orderId": 6, "side": "BUY", "price": "100", "qty": "1",
             "realizedPnl": "0", "time": 1766505600000, "positionSide": "BOTH"}


@pytest.mark.parametrize("over", [
    {"symbol": "BTCUSDT"}, {"id": "5"}, {"id": True}, {"id": 0}, {"id": 2**63}, {"orderId": None},
    {"side": "buy"}, {"positionSide": "X"}, {"price": "0"}, {"price": 100}, {"price": "NaN"},
    {"qty": "-1"}, {"qty": "0." + "0" * 18 + "1"}, {"price": "1" + "0" * 18},
    {"realizedPnl": None}, {"realizedPnl": "-1" + "0" * 18}, {"time": 0}, {"time": "1"}])
def test_strange_fill_is_refused(over):
    parse.fill(GOOD_FILL, "ETHUSDT")
    with pytest.raises(BadData):
        parse.fill(GOOD_FILL | over, "ETHUSDT")


def test_the_longest_numbers_that_fit():
    edge = {"id": 1, "qty": "0." + "0" * 17 + "1", "price": "9" * 18}
    f = parse.fill(GOOD_FILL | edge, "ETHUSDT")
    assert (f.fill_id, f.qty, f.price) == (1, D("1e-18"), D(10) ** 18 - 1)


@pytest.mark.parametrize("over", [
    {"symbol": "BTCUSDT"}, {"actualOrderId": 7}, {"actualOrderId": "x7"}, {"actualOrderId": "٣"},
    {"algoId": "1"}, {"triggerPrice": "0"}, {"triggerTime": 0}])
def test_strange_stop_is_refused(over):
    good = algo(actualOrderId="7", triggerTime=1766505600000)
    assert parse.stop_hit(good, "ETHUSDT").order_id == 7
    with pytest.raises(BadData):
        parse.stop_hit(good | over, "ETHUSDT")


# --- đọc từ sàn, cất vào DB (CL-C68 … CL-C70) -----------------------------------------------------


class Rig:
    """Sàn giả → luồng đọc thật → DB thật → thống kê thật."""

    def __init__(self, repo, env=TEST, now=NOW):
        self.repo, self.env = repo, env
        self.x = Exchange()
        self.x.now = now
        self.boot()

    def boot(self):
        self.trades = TradeStore(self.repo)
        self.feed = self.x.feed(self.env, IncomeStore(self.repo), self.trades)
        self.reviews = Reviews(self.feed, IncomeStore(self.repo), self.trades, clock=self.x.clock)
        return self

    def go(self, seconds=0.0):
        end = self.x.now + timedelta(seconds=seconds)
        while True:
            wait = self.feed.run_once()
            if self.x.now + timedelta(seconds=wait) > end:
                return self.reviews.view(30).review
            self.x.later(wait)

    def asked(self, path="/fapi/v1/userTrades"):
        n = self.x.calls.count(path)
        self.x.calls.clear()
        return n


@pytest.fixture
def pooled(pg_repo):
    """Giữ kết nối: chạy hàng giờ giả lập mà mỗi câu hỏi mở một kết nối thì cạn cổng mạng."""
    repo = SqlRepository(create_engine(pg_repo.engine.url))
    yield repo
    repo.engine.dispose()


@pytest.fixture
def rig(pooled):
    return Rig(pooled)


def test_trades_from_the_exchange_to_the_page(rig):
    x = rig.x
    x.now = NOW - 20 * DAY
    x.deal("1", "100")
    x.later(3600)
    x.stop_hit("95", "-1", "94.905")
    x.now = NOW
    r = rig.go(60)
    assert (r.closed, r.missing, r.odd, r.partial) == (1, 0, (), 0) and r.read_at is not None
    assert r.result == r.booked == D("-5.095") - D("0.0974525") and r.slips.mean == D("0.1")
    # Có lệnh mới: thấy trong vòng một phút, không phải đợi nhịp 5 phút.
    x.deal("-2", "100")
    r = rig.go(40)
    assert (r.trades[0].side, r.trades[0].closed_at, r.missing) == (SHORT, None, 0)


def test_nothing_new_costs_nothing(rig):
    rounds(rig.x, 2)
    rig.go(120)
    rig.asked()
    rig.go(600)
    assert rig.asked() == 0


def test_months_of_trades_are_filled_in_after_a_long_break(rig):
    x = rig.x
    for days in range(88, 0, -4):
        x.now = NOW - days * DAY
        rounds(x, 1, fee="0.0005")
    x.now = NOW
    r = rig.go(300)
    assert r.missing == 0 and rig.reviews.view(90).review.closed == 22
    # Tắt máy 9 ngày rồi bật lại.
    x.now += 2 * DAY
    rounds(x, 1)  # lần vào không mất phí nên không có dòng nào trong sổ
    x.now += 7 * DAY
    rig.boot()
    assert rig.go(180).missing == 0
    assert rig.reviews.view(90).review.closed == 20 + 1  # hai lệnh đầu đã quá 90 ngày


def test_a_busy_day_needs_many_pages(rig, monkeypatch):
    monkeypatch.setattr(fills_mod, "MAX_HISTORY", 7)
    real = rig.feed._fapi.user_trades
    asked = []

    def small(symbol, *keys, start_ms, end_ms):
        asked.append(start_ms)
        return real(symbol, *keys, start_ms=start_ms, end_ms=end_ms, limit=7)
    rig.feed._fapi.user_trades = small
    rig.x.now = NOW - DAY
    rounds(rig.x, 40)
    rig.x.now = NOW
    r = rig.go(120)
    assert (r.closed, r.missing) == (40, 0) and len(asked) < 30


def test_many_stops_are_paged_backwards(rig, monkeypatch):
    monkeypatch.setattr(fills_mod, "MAX_HISTORY", 7)
    for name in ("user_trades", "all_algo_orders"):
        real = getattr(rig.feed._fapi, name)
        monkeypatch.setattr(rig.feed._fapi, name, lambda s, *k, _r=real, **o: _r(s, *k, **o,
                                                                                 limit=7))
    rig.x.now = NOW - DAY
    for _ in range(9):
        rig.x.deal("1", "100", fee="0")
        rig.x.later(60)
        rig.x.stop_hit("95", "-1", "94")
        rig.x.later(60)
    rig.x.now = NOW
    assert rig.go(120).slips.count == 9


def test_stop_just_hit_waits_until_the_exchange_links_it(rig):
    """Lần khớp hiện ra trước, SL gắn mã lệnh sau vài giây: không được lỡ phần trượt giá."""
    x = rig.x
    x.deal("1", "100")
    rig.go(60)
    n = x.stop_hit("95", "-1", "94")
    x.old_algos[n]["actualOrderId"] = ""
    rig.asked()
    r = rig.go(12)
    assert (r.closed, r.missing) == (0, 1)  # sổ đã có dòng, lần khớp thì chưa hỏi
    assert rig.asked() == 0
    x.old_algos[n]["actualOrderId"] = str(29000000000 + n)
    assert rig.go(40).slips.count == 1


def spy(rig, limit=None) -> list[tuple]:
    """Mỗi lần hỏi lần khớp: (lúc hỏi, cặp, từ, tới)."""
    real, asked = rig.feed._fapi.user_trades, []

    def call(symbol, *keys, start_ms, end_ms):
        asked.append((rig.x.now, symbol, start_ms, end_ms))
        return real(symbol, *keys, start_ms=start_ms, end_ms=end_ms, **{"limit": limit} if limit
                    else {})
    rig.feed._fapi.user_trades = call
    return asked


def test_how_much_is_asked_at_once(rig, monkeypatch):
    """Mỗi nhịp hai khoảng, mỗi khoảng ba trang, để không làm chậm phần canh SL."""
    monkeypatch.setattr(fills_mod, "MAX_HISTORY", 7)
    asked = spy(rig, 7)
    rig.x.now = NOW - DAY
    rounds(rig.x, 40, fee="0.0005")
    rig.x.now = NOW
    r = rig.go(300)
    ticks = [sum(a[0] == t for a in asked) for t in dict.fromkeys(a[0] for a in asked)]
    assert (r.closed, r.missing) == (40, 0) and ticks[0] == 6 == max(ticks) and len(ticks) < 5


def test_page_that_ends_between_two_fills_of_the_same_moment(rig, monkeypatch):
    monkeypatch.setattr(fills_mod, "MAX_HISTORY", 7)
    spy(rig, 7)
    rig.x.now = NOW - DAY
    for _ in range(20):  # vào và ra cùng một mili-giây
        rig.x.deal("1", "100")
        rig.x.deal("-1", "101")
        rig.x.later(60)
    rig.x.now = NOW
    r = rig.go(300)
    assert (r.closed, r.missing) == (20, 0)


def test_missing_fills_of_one_window_are_asked_once(rig):
    """Bốn chỗ sàn không trả (hai chỗ cùng một lúc) và một cặp khác: mỗi cặp hỏi một lần."""
    x = rig.x
    x.now = NOW - 2 * DAY
    for symbol in ("ETHUSDT", "BTCUSDT"):
        x.deal("1", "100", symbol)
        x.deal("1", "100", symbol)
        x.later(60)
        x.deal("-1", "101", symbol)
        x.later(60)
        x.deal("-1", "101", symbol)
        x.later(60)
    x.trades.clear()
    x.now = NOW
    asked = spy(rig)
    assert rig.go(1800).missing == 8
    assert sorted(a[1] for a in asked) == ["BTCUSDT", "ETHUSDT"]
    asked.clear()
    rig.go(3600)
    assert sorted(a[1] for a in asked) == ["BTCUSDT", "ETHUSDT"]


@pytest.mark.parametrize("amt, side, held", [("-2", "BOTH", SHORT), ("2", "BOTH", LONG),
                                             ("-2", "SHORT", SHORT), ("2", "LONG", LONG)])
def test_open_position_that_matches_is_listed(rig, amt, side, held):
    rig.x.deal(amt, "100", side=side)
    rig.asked()
    r = rig.go(300)
    assert r.odd == () and [(t.side, t.qty) for t in r.trades] == [(held, 2)]
    assert rig.asked() == 1


def test_stop_that_triggered_long_before_it_filled(rig):
    """SL dạng lệnh giới hạn chạm trước, mười giờ sau mới khớp, và giữa đó có lần khớp khác."""
    x = rig.x
    x.now = NOW - DAY
    x.deal("2", "100")
    hit = x.now + MIN
    x.later(3600)
    x.deal("-1", "101")
    rig.go(120)
    x.later(9 * 3600)
    n = x.stop_hit("95", "-1", "94")
    ms = int(hit.timestamp() * 1000)
    x.old_algos[n] |= {"triggerTime": ms, "updateTime": ms}
    assert rig.go(300).slips.count == 1


def test_fee_prices_are_asked_once_an_hour(rig, monkeypatch):
    x, asked = rig.x, []
    real = rig.feed._fapi.premium_index
    monkeypatch.setattr(rig.feed._fapi, "premium_index",
                        lambda s, *a, **k: asked.append((x.now, s)) or real(s, *a, **k))
    x.now = NOW - 20 * DAY  # ngoài tuần này: sổ lãi lỗ không hỏi giá cho nó
    x.deal("1", "100", fee="0.0001", fee_asset="BNB")
    x.later(60)
    x.deal("-1", "100", fee="0")
    x.assets[:] = [a for a in x.assets if a["asset"] != "BNB"]
    x.now = NOW
    x.prices["BNBUSDT"] = "600"
    rig.go(3000)
    assert [s for _, s in asked] == ["BNBUSDT"]
    x.prices["BNBUSDT"] = "700"
    assert rig.go(500).trades[0].fees == -6
    r = rig.go(300)
    assert r.trades[0].fees == -7 and len(asked) == 2
    assert H <= asked[1][0] - asked[0][0] <= H + 70 * SEC


def test_fill_the_exchange_does_not_return(rig):
    """Nói là thiếu, hỏi lại mỗi giờ, và không chặn các lần khớp khác."""
    x = rig.x
    x.now = NOW - 5 * DAY
    rounds(x, 1, fee="0.0005")
    x.now = NOW - 3 * DAY
    rounds(x, 1, fee="0.0005")
    hidden = x.trades.pop(0)
    x.now = NOW
    r = rig.go(120)
    assert (r.missing, r.closed, r.partial) == (1, 1, 1) and not rig.feed.fills.busy
    rig.asked()
    rig.go(1800)
    assert rig.asked() == 0
    x.trades.insert(0, hidden)
    r = rig.go(2400)
    assert (r.missing, r.closed, r.partial) == (0, 2, 0) and rig.asked() == 1


def test_fills_without_any_row_are_found_by_size(rig):
    """Phí 0 và chưa có lãi lỗ: sổ không có dòng nào, chỉ thấy vị thế đổi."""
    x = rig.x
    rig.go(120)
    x.deal("1", "100", fee="0")
    r = rig.go(10)
    assert r.trades == () and r.odd == ()  # một nhịp thì chưa kết luận
    r = rig.go(150)
    assert len(r.trades) == 1 and r.odd == ()


def test_position_older_than_the_history_is_named(rig):
    x = rig.x
    x.now = NOW - 100 * DAY
    x.deal("1", "100")
    x.now = NOW
    r = rig.go(300)
    assert (r.odd, r.missing) == (("ETHUSDT",), 0)
    assert rig.asked() <= 2


def test_both_environments_and_keys_stay_apart(pooled):
    a = Rig(pooled)
    rounds(a.x, 1)
    assert a.go(120).closed == 1
    b = Rig(pooled, MAIN)
    assert b.go(120).closed == 0 and a.go(0).closed == 1


@pytest.mark.parametrize("path", ["/fapi/v1/userTrades", "/fapi/v1/allAlgoOrders"])
@pytest.mark.parametrize("answer", [
    httpx.Response(500, json={"code": -1000, "msg": "x"}), httpx.Response(200, json={"x": 1}),
    httpx.Response(200, json=[{"symbol": "BTCUSDT"}]), httpx.ConnectError("x"),
    httpx.Response(429, json={"code": -1003, "msg": "x"})])
def test_trouble_reading_fills_leaves_the_account_alone(rig, path, answer, caplog):
    x = rig.x
    rounds(x, 1)
    x.later(60)
    x.answers[path] = answer
    x.deal("1", "100")
    with caplog.at_level(logging.WARNING, "crypto_trading.account"):
        r = rig.go(60)
    assert r.missing >= 1 and r.closed == 0
    assert rig.feed.view().status is St.OK and len(rig.feed.view().account.positions) == 1
    said = [m for m in caplog.records if m.getMessage() == "chưa đọc được từng lần khớp"]
    assert len(said) == 1
    x.answers.clear()
    x.later(300)
    r = rig.go(120)
    assert (r.missing, r.closed) == (0, 1)


def test_database_trouble_leaves_the_account_alone(rig, monkeypatch):
    def broken(*_, **__):
        raise OperationalError("SELECT", {}, Exception())
    monkeypatch.setattr(rig.trades, "gaps", broken)
    rig.x.deal("1", "100")
    for _ in range(10):
        rig.feed.run_once()
        rig.x.later(10)
    assert rig.feed.view().status is St.OK and rig.feed.fills is None


def test_fee_coins_are_priced(rig):
    x = rig.x
    x.prices["BNBUSDT"] = "600"
    x.deal("1", "100", fee="0.0001", fee_asset="BNB")
    x.later(60)
    x.deal("-1", "110", fee="0")
    x.later(60)
    r = rig.go(60)
    assert (r.trades[0].fees, r.trades[0].unpriced) == (-6, False)
    # Hỏi giá hỏng: giữ giá cũ; giá lạ không dùng.
    x.answers["/fapi/v1/premiumIndex"] = httpx.Response(200, json={"symbol": "BNBUSDT",
                                                                   "markPrice": "0"})
    assert rig.go(4000).trades[0].fees == -6


def test_a_coin_without_a_price_is_said(rig):
    x = rig.x
    x.answers["/fapi/v1/premiumIndex"] = httpx.Response(400, json={"code": -1121, "msg": "x"})
    x.deal("1", "100", fee="0.0001", fee_asset="XYZ")
    x.later(60)
    x.deal("-1", "110", fee="0")
    assert rig.go(60).trades[0].unpriced


# --- luật lúc vào lệnh (CL-C71) -------------------------------------------------------------------


class Watch:
    """Sàn giả → luồng đọc thật → sổ lãi lỗ thật → ``EntryWatch`` thật; DB trong bộ nhớ."""

    def __init__(self, capital="1000", risk="2", leverage=30):
        self.x = Exchange()
        self.x.now = NOW
        self.blocks, self.saved, self.broken = [], [], False
        self.profile = RiskProfile(paper_capital=D(capital), risk_percent=D(risk),
                                   max_leverage=leverage, version=1, at=OLD, actor="user",
                                   daily_loss_percent=5, weekly_loss_percent=10)
        self.feed = self.x.feed(TEST)
        self.books = LossBooks(self.feed, lambda: [self.profile] if self.profile else [],
                               clock=self.x.clock)
        self.feed.on_read = EntryWatch(EntrySources(
            lambda: self.blocks, lambda: self.books.view().book, self._profile, self._save)).look

    def _profile(self):
        if isinstance(self.profile, Exception):
            raise self.profile
        return self.profile

    def _save(self, e):
        if self.broken:
            raise OperationalError("INSERT", {}, Exception())
        self.saved.append(e)

    def go(self, seconds):
        end = self.x.now + timedelta(seconds=seconds)
        while self.x.now < end:
            self.x.later(self.feed.run_once())
        return self.saved

    def enter(self, stop="99", **over):
        """Vào 1 ETH giá 100, SL đặt ngay."""
        self.x.deal("1", "100", **over)
        if stop:
            self.x.algos = [algo(trigger=stop, quantity="1")]


@pytest.fixture
def w():
    w = Watch()
    w.go(90)
    return w


def test_a_clean_entry(w):
    w.enter()
    at = w.x.now
    assert w.go(50) == []
    (e,) = w.go(40)
    assert (e.symbol, e.side) == ("ETHUSDT", LONG) and at <= e.seen_at <= at + 10 * SEC
    # Mất 1 + phí 0,0494505 + trượt 0,099 = 1,1484505 trên số dư 999,95.
    assert e.detail == {"broken": [], "unknown": [], "settled": True, "share": "0.12"}
    json.dumps(e.detail)
    assert len(w.go(300)) == 1  # mỗi lệnh ghi một lần


def test_no_stop_after_a_minute(w):
    w.x.margin["leverage"] = 31
    w.enter(stop=None)
    (e,) = w.go(90)
    assert e.detail["broken"] == ["NO_STOP", "OVER_LEVERAGE", "OVER_RISK"]
    assert e.detail["share"] == "3.14"  # mất hết ký quỹ 31,35 trên 999,95


def test_a_stop_set_within_the_minute_is_fine(w):
    w.enter(stop=None)
    w.go(40)
    w.x.algos = [algo(trigger="99", quantity="1")]
    assert w.go(50)[0].detail["broken"] == []


def test_risk_uses_the_profile(w):
    w.profile = w.profile.model_copy(update={"risk_percent": D("0.11"), "max_leverage": 17})
    w.enter()
    assert w.go(90)[0].detail["broken"] == ["OVER_LEVERAGE", "OVER_RISK"]


def test_liquidation_before_the_stop_is_far_enough(w):
    w.enter(stop="60")  # thanh lý ở 50: xa 50, cần 60
    assert "LIQ_CLOSE" in w.go(90)[0].detail["broken"]


def test_two_trades_share_the_total(w):
    w.enter()
    w.go(120)
    w.x.deal("15", "1", "XRPUSDT")
    w.x.algos.append(algo(trigger="0.55", quantity="15", symbol="XRPUSDT"))
    w.saved.clear()
    (e,) = w.go(90)
    assert e.symbol == "XRPUSDT" and "OVER_TOTAL" not in e.detail["broken"]
    w.x.deal("30", "1", "ADAUSDT")  # riêng lệnh này lỗ 13,6; cả ba lệnh 21,6 trên 999,9
    w.x.algos.append(algo(trigger="0.55", quantity="30", symbol="ADAUSDT"))
    w.saved.clear()
    (e,) = w.go(90)
    assert "OVER_TOTAL" in e.detail["broken"] and "OVER_RISK" not in e.detail["broken"]


@pytest.mark.parametrize("percent, over", [("2.14", True), ("2.15", False)])
def test_the_total_follows_the_users_own_number(w, percent, over):  # DEC-87
    # Mỗi coin XRP, ADA: vào 1, SL 0,55 khớp 0,54945, phí thoát 0,0002747 → lỗ 0,4508247; 45 coin
    # là 20,2871. BTC: SL 99 khớp 98,901, phí 0,04945 → 1,1485. Cộng 21,4356 / 999,9 = 2,144 %.
    w.profile = w.profile.model_copy(update={"risk_percent": D(percent)})
    w.enter()
    w.go(120)
    for symbol, qty in (("XRPUSDT", "15"), ("ADAUSDT", "30")):
        w.x.deal(qty, "1", symbol)
        w.x.algos.append(algo(trigger="0.55", quantity=qty, symbol=symbol))
    w.saved.clear()
    assert [("OVER_TOTAL" in e.detail["broken"], "OVER_RISK" in e.detail["broken"])
            for e in w.go(90)] == [(over, False)] * 2


@pytest.mark.parametrize("block, where", [
    (EntryBlock(BlockReason.CALENDAR_HIGH, event=EconomicEvent.CPI), "broken"),
    (EntryBlock(BlockReason.FUNDING_HIGH, "ETHUSDT"), "broken"),
    (EntryBlock(BlockReason.FED_NEWS_UNKNOWN), "unknown"),
    (EntryBlock(BlockReason.FUNDING_HIGH, "BTCUSDT"), None),
    (EntryBlock(BlockReason.CANDLES_BAD, "ETHUSDT"), None)])
def test_blocks_are_read_at_the_entry(w, block, where):
    w.blocks = [block]
    w.enter()
    w.go(20)
    w.blocks = []  # hết chặn trước khi đủ một phút: lúc vào vẫn là đang bị chặn
    d = w.go(70)[0].detail
    assert d["broken"] == ([block.reason.value] if where == "broken" else [])
    assert d["unknown"] == ([block.reason.value] if where == "unknown" else [])


def test_block_that_starts_after_the_entry_does_not_count(w):
    w.enter()
    w.go(20)
    w.blocks = [EntryBlock(BlockReason.CALENDAR_HIGH)]
    assert w.go(70)[0].detail["broken"] == []


def test_entering_after_the_daily_limit(w):
    w.x.pay("-51")
    w.go(60)
    w.enter()
    assert w.go(90)[0].detail["broken"] == ["DAY_LIMIT"]


def test_the_losing_trade_itself_is_not_blamed(w):
    """Chạm mức **vì** lệnh này lỗ thì lúc vào chưa vướng luật."""
    w.enter()
    w.go(20)
    w.x.pay("-120")
    assert w.go(70)[0].detail["broken"] == []


def test_a_new_day_clears_the_daily_limit():
    w = Watch()
    w.x.now = TODAY - 3 * MIN  # 6:57 sáng VN thứ Năm
    w.go(80)
    w.x.pay("-51")
    while w.x.now < TODAY - 5 * SEC:
        w.go(1)
    while w.x.now < TODAY:
        w.x.later(1)
    w.enter()
    d = w.go(90)[0].detail
    assert "DAY_LIMIT" not in d["broken"]


def test_ledger_not_ready_is_unknown():
    w = Watch()
    w.go(20)  # sổ lãi lỗ cần một phút
    w.enter()
    assert w.go(90)[0].detail["unknown"] == ["LEDGER"]


def test_positions_seen_at_startup_are_not_judged():
    w = Watch()
    w.enter(stop=None)
    assert w.go(300) == []
    w.x.deal("1", "50", "SOLUSDT")  # lệnh mới sau đó thì có
    assert [e.symbol for e in w.go(120)] == ["SOLUSDT"]


@pytest.mark.parametrize("gap, judged", [(45, True), (65, False)])
def test_after_losing_the_connection(w, gap, judged):
    w.x.later(gap)
    w.enter()
    assert bool(w.go(90)) is judged


def test_lost_in_the_first_minute_gives_no_verdict(w):
    w.enter(stop=None)
    w.go(20)
    w.x.later(120)
    assert w.go(120) == []


def test_closed_within_the_minute(w):
    w.enter(stop=None)
    w.go(20)
    w.x.deal("-1", "101")
    (e,) = w.go(30)
    assert e.detail == {"broken": [], "unknown": [], "settled": False, "share": None}


def test_adding_is_not_a_new_entry(w):
    w.enter()
    w.go(120)
    w.x.deal("1", "100")
    assert len(w.go(120)) == 1


def test_profile_missing_or_unreadable(w):
    w.profile = None
    w.enter()
    d = w.go(90)[0].detail
    assert d["broken"] == [] and d["share"] == "0.12"
    w.x.deal("-1", "100")
    w.go(20)
    w.saved.clear()
    w.profile = RuntimeError("DB")
    w.enter()
    d = w.go(90)[0].detail
    assert (d["broken"], d["unknown"], d["share"]) == ([], ["RISK"], None)


def test_saving_is_retried_then_dropped(w, caplog):
    w.broken = True
    w.enter()
    w.go(120)
    w.broken = False
    assert len(w.go(20)) == 1
    w.x.deal("-1", "100")
    w.go(20)
    w.broken = True
    w.enter()
    w.go(entries_mod.KEEP_TRYING.total_seconds() + 60)
    w.broken = False
    assert len(w.go(60)) == 1


def test_a_broken_watcher_does_not_stop_the_reading(w, caplog):
    def boom(_):
        raise ZeroDivisionError
    w.feed.on_read = boom
    with caplog.at_level(logging.WARNING, "crypto_trading.account"):
        for _ in range(5):
            w.feed.run_once()
            w.x.later(10)
    assert w.feed.view().status is not St.UNREADABLE
    assert [m.getMessage() for m in caplog.records].count("chưa xét được luật lúc vào lệnh") == 1


def held(stop="99", symbol="ETHUSDT", **over) -> AccountPosition:
    """1 cái mua giá 100, SL 99. Chạm SL mất 1 + trượt 0,099 + phí 0,0494505 = 1,1484505."""
    x = dict(symbol=symbol, side=LONG, qty=D(1), entry=D(100), mark=D(100), liquidation=D(50),
             leverage=20, isolated=True, margin=D(50), margin_asset="USDT", notional=D(100),
             unrealized=D(0), protection=Protection.FULL, covered=D(1),
             exits=(ExitOrder(kind=ExitKind.STOP, trigger=D(stop), closes_all=True, counted=True),))
    return AccountPosition(**x | over)


class Snapshots:
    """Đưa thẳng ảnh chụp tài khoản vào ``EntryWatch`` để đặt được con số đúng ranh giới."""

    def __init__(self, capital: str | None = "1000", wallet="1000", risk="2", leverage=30):
        self.wallet, self.saved, self.fail = D(wallet), [], False
        profile = None if capital is None else RiskProfile(
            paper_capital=D(capital), risk_percent=D(risk), max_leverage=leverage, version=1,
            daily_loss_percent=5, weekly_loss_percent=10,
            at=OLD, actor="user")
        self.watch = EntryWatch(EntrySources(lambda: (), lambda: None, lambda: profile, self.save))

    def save(self, e):
        if self.fail:
            raise OperationalError("INSERT", {}, Exception())
        self.saved.append(e)

    def see(self, after: timedelta, *positions) -> None:
        self.watch.look(AccountSnapshot(
            env=TEST, read_at=NOW + after, wallet=self.wallet, available=D(1), unrealized=D(0),
            hedge_mode=False, multi_assets=False, positions=positions))

    def judge(self, *positions, before=()) -> dict:
        self.see(0 * SEC, *before)
        self.see(10 * SEC, *positions)
        for n in (30, 50, 70):
            self.see(n * SEC, *positions)
        (e,) = self.saved
        assert e.seen_at == NOW + 10 * SEC
        return e.detail


@pytest.mark.parametrize("capital, wallet, over", [
    ("57.43", "1000", False), ("57.42", "1000", True),
    # Vốn tính theo số nhỏ hơn giữa hồ sơ và số dư ví (DEC-60).
    ("1000", "57.422525", False), ("1000", "57.4225", True),
    (None, "57.422525", False), (None, "57.4225", True)])
def test_exactly_two_percent_is_allowed(capital, wallet, over):
    d = Snapshots(capital, wallet).judge(held())
    assert d["broken"] == (["OVER_RISK"] if over else []) and d["unknown"] == ["LEDGER"]


@pytest.mark.parametrize("wallet, over", [
    ("114.84505", False), ("114.845", True), ("115", False)])
def test_exactly_two_percent_together_is_allowed(wallet, over):
    d = Snapshots(None, wallet).judge(held("99", "BTCUSDT"), held(), before=[held("99", "BTCUSDT")])
    assert d["broken"] == (["OVER_TOTAL"] if over else [])


@pytest.mark.parametrize("stop, liquidation, close", [
    ("99", "98.5", False), ("99", "98.51", True),  # đúng 1,5 lần là vừa đủ (DEC-35)
    ("99.5", "99.4", True), ("99.5", "99.25", False),  # cách nhau chưa tới 1 USDT
    ("100", "99.9", False), ("101", "99.9", False)])  # SL ở giá vào hoặc đã có lãi
def test_liquidation_must_be_far_from_the_stop(stop, liquidation, close):
    d = Snapshots().judge(held(stop, liquidation=D(liquidation)))
    assert d["broken"] == (["LIQ_CLOSE"] if close else [])


@pytest.mark.parametrize("capital, most, leverage, over", [
    ("1000", 20, 20, False), ("1000", 20, 21, True), (None, 20, 30, False), (None, 20, 31, True)])
def test_leverage_limit(capital, most, leverage, over):
    d = Snapshots(capital, leverage=most).judge(held(leverage=leverage))
    assert d["broken"] == (["OVER_LEVERAGE"] if over else [])


@pytest.mark.parametrize("wallet, share", [("0", None), ("-3", None), ("1", "114.85")])
def test_no_money_to_compare_with(wallet, share):
    d = Snapshots(None, wallet).judge(held())
    assert d["share"] == share and ("RISK" in d["unknown"]) is (share is None)


def test_margin_that_is_not_usdt_is_unknown():
    d = Snapshots().judge(held(margin_asset="USDC"))
    assert d["unknown"] == ["LEDGER", "RISK"] and d["share"] is None
    other = held("99", "BTCUSDT", margin_asset="USDC")  # lệnh kia không tính được: tổng là ít nhất
    d = Snapshots().judge(other, held(), before=[other])
    assert d["unknown"] == ["LEDGER", "RISK"] and d["share"] == "0.12"


@pytest.mark.parametrize("gap, seen", [(0, True), (60, True), (61, False), (-1, False)])
def test_how_far_apart_two_readings_may_be(gap, seen):
    s = Snapshots()
    s.see(0 * SEC)
    for n in range(4):
        s.see((gap + 30 * n) * SEC, held())
    assert bool(s.saved) is seen


def test_verdict_comes_at_exactly_one_minute():
    s = Snapshots()
    for n in (0, 10, 40, 69):
        s.see(n * SEC, *([held()] if n else []))
    assert s.saved == []
    s.see(70 * SEC, held())
    assert len(s.saved) == 1 and s.saved[0].detail["settled"]


@pytest.mark.parametrize("last, kept", [(30 * MIN, True), (30 * MIN + SEC, False)])
def test_how_long_saving_is_retried(last, kept):
    s = Snapshots()
    s.fail = True
    s.see(-10 * SEC)
    s.see(0 * SEC, held())
    s.see(MIN, held())
    s.see(last, held())
    s.fail = False
    s.see(last + SEC, held())
    assert bool(s.saved) is kept


# --- hai ngày, và khi nào thì đủ để nói (CL-C72) --------------------------------------------------


def test_yesterday_and_last_week(rig):
    x = rig.x
    monday = datetime(2026, 12, 28, tzinfo=UTC)
    x.now = monday - 5 * DAY
    rounds(x, 1, "90")
    x.now = monday - 23 * H
    x.deal("1", "100")
    x.now = monday - SEC
    x.deal("-1", "103")
    x.now = monday
    x.pay("-9", "FUNDING_FEE")  # đã là ngày mới
    x.later(20)
    assert not rig.reviews.ready(x.now)
    rig.go(90)
    assert rig.reviews.ready(x.now)
    day, week = rig.reviews.before(x.now)
    assert (day.result, day.fees, day.funding, day.closed, day.any) == (
        D("2.8985"), D("-0.1015"), 0, 1, True)
    assert (week.result, week.closed) == (D("-7.1015"), 2)
    x.now += DAY
    rig.go(60)
    day, week = rig.reviews.before(x.now)
    assert (day.result, day.closed, day.any, week) == (-9, 0, True, None)
    x.now += DAY
    rig.go(60)
    assert not rig.reviews.before(x.now)[0].any


@pytest.mark.parametrize("at, kind, asset, said", [
    (-H, "COMMISSION", "XYZ", True), (-H, "COMMISSION", "USDT", False),
    (-H, "TRANSFER", "XYZ", False),  # nạp rút không phải lãi lỗ
    (H, "COMMISSION", "XYZ", False), (-25 * H, "COMMISSION", "XYZ", False)])  # của ngày khác
def test_yesterday_says_when_a_coin_has_no_price(rig, at, kind, asset, said):
    x = rig.x
    x.answers["/fapi/v1/premiumIndex"] = httpx.Response(400, json={"code": -1121, "msg": "x"})
    x.pay("-0.01", kind, asset=asset, at=TODAY + at)
    rig.go(120)
    assert rig.reviews.before(x.now)[0].unpriced is said


def test_trades_closed_exactly_at_midnight(rig):
    """Đóng đúng 7 giờ sáng VN là của ngày mới, cả tiền lẫn số lệnh."""
    x = rig.x
    for at, price in ((TODAY - DAY, "101"), (TODAY, "110")):
        x.now = at - MIN
        x.deal("1", "100", fee="0")
        x.now = at
        x.deal("-1", price, fee="0")
    rig.go(120)
    day, _ = rig.reviews.before(x.now)
    assert (day.closed, day.result) == (1, 1)


def test_ready_only_after_the_new_day_is_read(rig):
    x = rig.x
    x.now = TODAY - 100 * SEC
    rig.go(99)
    x.now = TODAY + SEC
    assert not rig.reviews.ready(x.now)  # đã đọc, nhưng là của ngày cũ
    while x.now < TODAY + 29 * SEC:
        rig.go(0)
        x.later(1)
    assert not rig.reviews.ready(x.now)  # sàn có thể còn ghi trễ dòng của ngày cũ
    rig.go(15)
    assert rig.reviews.ready(x.now)  # không phải đợi nhịp 5 phút
    assert TODAY + 30 * SEC <= rig.feed.saved_at <= TODAY + 45 * SEC
    x.later(16 * 60)  # luồng đọc đứng
    assert not rig.reviews.ready(x.now)


# --- API ------------------------------------------------------------------------------------------


def test_review_through_the_real_app(pg_repo, cfg):  # noqa: F811
    x = Exchange()
    x.now = NOW
    feed = x.feed(TEST, IncomeStore(pg_repo), TradeStore(pg_repo))
    app = create_app(pg_repo, cfg, binance_env=TEST, clock=x.clock, account=feed,
                     account_setup=AccountSetup.READY)
    client = TestClient(app, base_url=URL, headers={"Origin": URL})
    assert client.get("/api/account/review").status_code == 401
    login(client)

    def run(seconds):
        end = x.now + timedelta(seconds=seconds)
        while x.now < end:
            x.later(feed.run_once())
    run(90)
    assert feed.on_read is not None
    x.deal("1", "100")
    run(90)
    x.deal("-1", "110")
    run(60)
    got = client.get("/api/account/review?days=7").json()
    assert (got["status"], got["env"]) == ("OK", "TESTNET")
    r = got["review"]
    assert (r["closed"], r["days"], r["judged"], r["broke"]) == (1, 7, 1, 1)
    assert "NO_STOP" in r["trades"][0]["rules"]["broken"]
    assert client.get("/api/account/review").json()["review"]["days"] == 30
    for bad in ("1", "0", "-7", "x", "91"):
        assert client.get(f"/api/account/review?days={bad}").status_code == 422


@pytest.mark.parametrize("setup, status", [(AccountSetup.OFF, "OFF"),
                                           (AccountSetup.BAD_KEY, "BAD_CONFIG")])
def test_review_without_a_key(db, cfg, setup, status):  # noqa: F811
    app = create_app(db, cfg, binance_env=TEST, account_setup=setup)
    client = TestClient(app, base_url=URL, headers={"Origin": URL})
    login(client)
    assert client.get("/api/account/review").json() == {"status": status, "env": None,
                                                        "review": None}


def test_unsafe_key_shows_nothing():
    feed = SimpleNamespace(env=MAIN, account="a", view=lambda: SimpleNamespace(
        status=St.KEY_UNSAFE))
    r = Reviews(feed, None, None, clock=lambda: NOW)
    assert r.view(30) == ReviewView(status=St.KEY_UNSAFE, env=MAIN)
    assert r.calendar() == CalendarView(status=St.KEY_UNSAFE, env=MAIN)


def test_income_helper_is_the_real_shape():
    """Dòng funding của sàn giả không mang mã lần khớp, như dòng thật."""
    assert income("1", "FUNDING_FEE", NOW)["tradeId"] == "" and day_start(NOW) == TODAY
