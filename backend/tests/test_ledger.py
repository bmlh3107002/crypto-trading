"""MAN-05: sổ lãi lỗ ngày, tuần lấy từ sàn. Bảng case: ``docs/giai-doan/CL-canh-lenh.md``."""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import httpx
import pytest
from fastapi.testclient import TestClient

from crypto_trading.account import income as income_mod
from crypto_trading.account.books import LedgerView, LossBooks
from crypto_trading.account.feed import AccountStatus as St
from crypto_trading.account.feed import ReadProblem as P
from crypto_trading.account.ledger import MOVES, TRADING, Facts, loss_book, lowest, opening
from crypto_trading.account.parse import BadData
from crypto_trading.account.parse import income as parse_income
from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.config.account import AccountSetup
from crypto_trading.contracts.account import AccountPosition, AccountSnapshot
from crypto_trading.contracts.account import Protection as Pr
from crypto_trading.contracts.account_ledger import LossBook
from crypto_trading.contracts.risk_profile import RiskProfile, RiskSettings
from crypto_trading.storage.account_income import IncomeStore
from crypto_trading.storage.risk_profile import RiskProfileStore
from tests import ledger_oracle as oracle
from tests.account_exchange import KEYS, Exchange, income, risk
from tests.test_alerts import cfg, db  # noqa: F401
from tests.test_auth import URL, login

MAIN, TEST = BinanceEnv.MAINNET, BinanceEnv.TESTNET
#: Thứ Năm, 12 giờ trưa VN.
NOW = datetime(2026, 12, 24, 5, 0, tzinfo=UTC)
MON, TODAY = datetime(2026, 12, 21, tzinfo=UTC), datetime(2026, 12, 24, tzinfo=UTC)
SEC, MIN, H, DAY = (timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1),
                    timedelta(days=1))
OLD = datetime(2026, 1, 1, tzinfo=UTC)


def profile(capital="1000", at=OLD, version=1, day="5", week="10") -> RiskProfile:
    return RiskProfile(paper_capital=D(capital), risk_percent=2, max_leverage=30, version=version,
                       daily_loss_percent=D(day), weekly_loss_percent=D(week),
                       at=at, actor="user")


PROFILE = (profile(),)


def snap(wallet, positions=(), at=NOW) -> AccountSnapshot:
    return AccountSnapshot(env=MAIN, read_at=at, wallet=D(wallet), available=D(wallet),
                           unrealized=D(0), hedge_mode=False, multi_assets=False,
                           positions=positions)


def position(unrealized, asset="USDT", symbol="ETHUSDT", margin="10") -> AccountPosition:
    return AccountPosition(symbol=symbol, side=Side.LONG, qty=D(1), entry=D(100), mark=D(99),
                           liquidation=D(91), leverage=10, isolated=True, margin=D(margin),
                           margin_asset=asset, notional=D(99), unrealized=D(unrealized),
                           protection=Pr.NONE, covered=D(0))


def book(rows=(), wallet="1000", *, profiles=PROFILE, positions=(), start=MON, now=NOW,
         prices=None, gap="0") -> LossBook:
    """``wallet``: số dư **bây giờ**. ``gap``: phần số dư đổi mà không có dòng nào."""
    parsed = tuple(sorted((parse_income(r | {"tranId": i}) for i, r in enumerate(rows)),
                          key=lambda r: r.at))
    a = snap(wallet, positions)
    return loss_book(Facts(start, parsed, opening(a.wallet, parsed) - D(gap), prices or {}, now),
                     a, profiles, now)


def pnl(amount, at, kind="REALIZED_PNL", **over):
    return income(amount, kind, at, **over)


# --- số tính tay (CL-C46) -------------------------------------------------------------------------


def test_day_and_week_by_hand():
    # Đầu tuần 1.000. Thứ Ba lỗ 30, phí 0,5 → 969,5. Hôm nay lãi 4, phí 0,6, funding −0,1, lỗ 20.
    rows = [pnl("-30", MON + 30 * H), pnl("-0.5", MON + 30 * H, "COMMISSION"),
            pnl("4", TODAY + H), pnl("-0.6", TODAY + H, "COMMISSION"),
            pnl("-0.1", TODAY + 2 * H, "FUNDING_FEE"), pnl("-20", TODAY + 3 * H)]
    b = book(rows, "952.8")
    assert (b.day.base, b.day.limit) == (D("969.5"), D("48.475"))
    assert (b.day.realized, b.day.fees, b.day.funding) == (D("-16.7"), D("-0.6"), D("-0.1"))
    assert (b.day.worst, b.day.used, b.day.left) == (D("-16.7"), D("16.7"), D("31.775"))
    assert (b.week.base, b.week.limit, b.week.realized) == (D(1000), D(100), D("-47.2"))
    assert (b.week.fees, b.week.funding, b.week.left) == (D("-1.1"), D("-0.1"), D("52.8"))
    assert (b.day.start, b.day.until) == (TODAY, TODAY + DAY)
    assert (b.week.start, b.week.until) == (MON, MON + 7 * DAY)
    assert (b.equity, b.capital, b.floating, b.open_risk) == (D("952.8"), D(1000), 0, 0)
    assert not (b.day.hit or b.week.hit) and b.complete


def test_no_trades_means_full_room():
    b = book()
    assert (b.day.limit, b.day.left, b.week.limit, b.week.left) == (50, 50, 100, 100)
    assert b.day.realized == b.day.worst == b.day.used == 0


@pytest.mark.parametrize("loss,hit", [("-49.99999999", False), ("-50", True), ("-50.01", True)])
def test_the_limit_is_reached_exactly(loss, hit):
    b = book([pnl(loss, TODAY + H)], str(1000 + D(loss)))
    assert b.day.hit is hit and not b.week.hit
    assert b.day.left == (0 if hit else D("0.00000001"))


def test_week_limit_is_reached_over_several_days():
    rows = [pnl("-40", MON + i * DAY + H) for i in range(3)]
    b = book(rows, "880")
    assert b.week.hit and not b.day.hit and b.day.realized == 0
    # Ngày tính trên vốn đầu ngày: 880 × 5 %.
    assert b.day.limit == 44


def test_hit_stays_after_winning_it_back():  # DEC-61
    rows = [pnl("-60", TODAY + H), pnl("70", TODAY + 2 * H)]
    b = book(rows, "1010")
    assert b.day.hit and (b.day.realized, b.day.worst, b.day.used, b.day.left) == (10, -60, 0, 0)


def test_slippage_past_the_limit_is_counted_in_full():
    b = book([pnl("-180", TODAY + H)], "820")
    assert b.day.hit and b.week.hit and b.day.worst == -180 and b.day.used == 180


# --- ranh giới ngày, tuần (CL-C47, DEC-58) --------------------------------------------------------


def test_closing_around_seven_in_the_morning():
    rows = [pnl("-10", TODAY - SEC), pnl("-3", TODAY)]
    b = book(rows, "987")
    assert (b.day.realized, b.week.realized, b.day.base) == (-3, -13, 990)


def test_a_new_day_and_a_new_week_start_clean():
    rows = [pnl("-60", TODAY + H)]
    hit = book(rows, "940")
    assert hit.day.hit
    after = book(rows, "940", now=TODAY + DAY)
    assert not after.day.hit and after.day.limit == 47 and after.week.realized == -60
    # Lịch sử vẫn là của tuần cũ (vài giây đầu tuần mới): tuần mới tính đúng từ thứ Hai.
    monday = book(rows, "940", now=MON + 7 * DAY)
    assert (monday.week.realized, monday.week.base, monday.day.realized) == (0, 940, 0)


def test_history_that_starts_too_late_is_refused():
    with pytest.raises(ValueError, match="không đủ dài"):
        book(start=MON + 7 * DAY)


# --- nạp, rút, vốn trong hồ sơ (CL-C48, DEC-60) ---------------------------------------------------


def test_deposits_and_withdrawals_are_not_profit_or_loss():
    rows = [pnl("500", TODAY + H, "TRANSFER"), pnl("-200", TODAY + 2 * H, "TRANSFER")]
    b = book(rows, "1300", profiles=(profile("9999"),))
    assert b.day.realized == b.week.realized == 0 and b.day.moved == 300
    assert b.day.base == b.week.base == 1300  # chưa có lệnh nào: vốn là số đang có


def test_topping_up_after_a_loss_does_not_loosen_the_limit():
    rows = [pnl("-49", TODAY + H), pnl("1000", TODAY + 2 * H, "TRANSFER"),
            pnl("-2", TODAY + 3 * H)]
    b = book(rows, "1949", profiles=(profile("9999"),))
    assert b.day.base == b.week.base == 1000 and b.day.hit


def test_withdrawing_after_a_loss_tightens_at_once():
    rows = [pnl("-30", TODAY + H), pnl("-500", TODAY + 2 * H, "TRANSFER")]
    b = book(rows, "470")
    assert b.day.base == 500 and b.day.limit == 25 and b.day.hit
    back = book([*rows, pnl("500", TODAY + 3 * H, "TRANSFER")], "970")
    assert back.day.base == 500 and back.day.hit  # nạp lại không nới


def test_first_deposit_of_the_week_is_the_capital():
    """Ví trống đầu tuần, nạp 100 rồi đánh: mức là 5 % của 100, không phải của 0."""
    rows = [pnl("100", TODAY + H, "TRANSFER"), pnl("-2", TODAY + 2 * H)]
    b = book(rows, "98")
    assert b.day.base == b.week.base == 100 and not b.day.hit


def test_deposit_in_the_same_second_as_the_first_trade_does_not_loosen():
    rows = [pnl("1000", TODAY + H, "TRANSFER"), pnl("-1", TODAY + H)]
    assert book(rows, "1999", profiles=(profile("9999"),)).day.base == 1000


def test_loss_limits_are_the_users_own():  # CL-C76, DEC-87
    b = book(profiles=(profile("100", day="30", week="70"),))
    assert (b.day.percent, b.day.limit, b.week.percent, b.week.limit) == (30, 30, 70, 70)
    none = book(profiles=())  # chưa nhập năm số: theo mức cũ, DEC-05
    assert (none.day.percent, none.day.limit, none.week.percent, none.week.limit) == (
        5, 50, 10, 100)


def test_raising_the_limits_after_a_trade_waits_for_the_next_period():  # CL-C76, DEC-61
    lost = [pnl("-50", TODAY + H)]
    old, wide = profile(day="5"), profile(at=TODAY + 2 * H, version=2, day="30", week="70")
    b = book(lost, "950", profiles=(old, wide))
    assert (b.day.percent, b.day.hit, b.week.percent) == (5, True, 10)
    # Lưu trước lệnh đầu tiên của kỳ thì dùng ngay; hạ xuống thì siết ngay.
    early = profile(at=TODAY, version=2, day="30", week="70")
    assert not book(lost, "950", profiles=(old, early)).day.hit
    tight = profile(at=TODAY + 2 * H, version=2, day="2", week="4")
    b = book(lost, "950", profiles=(old, tight))
    assert (b.day.percent, b.week.percent, b.week.hit) == (2, 4, True)


def test_smaller_of_wallet_and_profile():
    assert book(wallet="80").day.base == book(wallet="80").equity == 80
    assert book(wallet="5000").day.base == book(wallet="5000").equity == 1000
    none = book(wallet="5000", profiles=())
    assert (none.day.base, none.equity, none.capital) == (5000, 5000, None)


def test_raising_the_profile_after_a_loss_does_not_loosen():
    rows = [pnl("-9", TODAY + H)]
    ps = (profile("200"), profile("2000", TODAY + 2 * H, 2))
    b = book(rows, "4000", profiles=ps)
    assert b.day.base == b.week.base == 200 and b.equity == 2000
    # Lưu trước lệnh đầu tiên thì được dùng.
    early = (profile("200"), profile("2000", TODAY, 2))
    assert book(rows, "4000", profiles=early).day.base == 2000


def test_empty_or_negative_wallet():
    b = book([pnl("-1000", TODAY + H)], "0")
    assert b.day.hit and b.week.hit and b.equity == 0
    assert book(wallet="0").day.limit == 0 and not book(wallet="0").day.hit
    assert book(wallet="-5").day.limit == 0


# --- lỗ đang treo, rủi ro lệnh đang mở (CL-C49) ---------------------------------------------------


def test_floating_losses_count_and_floating_gains_do_not():
    b = book([pnl("-10", TODAY + H)], "990", positions=(position("-25"), position("40")))
    assert (b.floating, b.day.used, b.day.left) == (-25, 35, 15)
    assert not b.day.hit  # chưa chốt thì chưa phải chạm mức
    deep = book(positions=(position("-60"),))
    assert (deep.day.used, deep.day.left, deep.day.hit) == (60, 0, False)


def test_profit_today_offsets_a_floating_loss():
    b = book([pnl("30", TODAY + H)], "1030", positions=(position("-25"),))
    assert b.day.used == 0 and b.day.left == b.day.limit


def test_open_risk_comes_from_the_positions():
    b = book(positions=(position("-1", margin="10"),))
    assert b.open_risk == 10 and not b.open_risk_partial
    other = book(positions=(position("-1", "USDC"),), prices={"USDC": D(1)})
    assert other.open_risk_partial and other.floating == -1 and other.complete


# --- đồng khác, loại dòng lạ, thiếu dòng (CL-C50, CL-C51) -----------------------------------------


def test_fee_paid_in_bnb_is_converted():
    rows = [pnl("-20", TODAY + H), pnl("-0.01", TODAY + H, "COMMISSION", asset="BNB")]
    b = book(rows, "980", prices={"BNB": D(600)})
    assert (b.day.fees, b.day.realized, b.day.base) == (-6, -26, 1000) and b.complete


def test_unknown_price_is_said_not_guessed():
    b = book([pnl("-0.01", TODAY + H, "COMMISSION", asset="BNB")])
    assert b.unpriced == ("BNB",) and not b.complete and b.day.realized == 0


def test_strange_rows_are_named_and_never_soften_a_loss():
    rows = [pnl("-60", TODAY + H), pnl("55", TODAY + 2 * H, "MOON_BONUS")]
    b = book(rows, "995")
    assert b.unknown_kinds == ("MOON_BONUS",) and not b.complete
    assert b.day.realized == -60 and b.day.hit and b.day.moved == 55


@pytest.mark.parametrize("kind", ["REFERRAL_KICKBACK", "COMMISSION_REBATE", "WELCOME_BONUS",
                                  "FEE_RETURN", "BFUSD_REWARD"])
def test_bonuses_do_not_count_as_winning(kind):
    b = book([pnl("-60", TODAY + H), pnl("55", TODAY + 2 * H, kind)], "995")
    assert b.day.realized == -60 and b.complete


def test_every_documented_kind_is_sorted():
    documented = """TRANSFER WELCOME_BONUS REALIZED_PNL FUNDING_FEE COMMISSION INSURANCE_CLEAR
        REFERRAL_KICKBACK COMMISSION_REBATE API_REBATE CONTEST_REWARD CROSS_COLLATERAL_TRANSFER
        OPTIONS_PREMIUM_FEE OPTIONS_SETTLE_PROFIT INTERNAL_TRANSFER AUTO_EXCHANGE
        DELIVERED_SETTELMENT COIN_SWAP_DEPOSIT COIN_SWAP_WITHDRAW POSITION_LIMIT_INCREASE_FEE
        STRATEGY_UMFUTURES_TRANSFER FEE_RETURN BFUSD_REWARD SPECIAL_FUNDING_FEE""".split()
    assert set(documented) == TRADING | MOVES and not TRADING & MOVES


def test_missing_rows_show_up_as_a_gap():
    lost = book([pnl("-5", TODAY + H)], "980", gap="-15")
    assert lost.unexplained == -15 and not lost.complete
    assert lost.day.base == 985  # tiền mất chưa rõ vì sao: tính chặt, không coi vốn vẫn 1.000
    # Tiền vào chưa có dòng: không coi là vốn.
    more = book(wallet="1500", gap="500", profiles=(profile("9999"),))
    assert more.unexplained == 500 and more.day.base == more.equity == 1000
    assert book(gap="0.0001").complete and book(gap="-0.0001").complete
    assert not book(gap="0.00010001").complete


def test_lowest_adds_up_a_whole_second_first():
    a, b = TODAY, TODAY + SEC
    assert lowest([(a, D(-9)), (a, D(10)), (b, D(-3))]) == -2
    assert lowest([(a, D(-9)), (b, D(10))]) == -9
    assert lowest([]) == lowest([(a, D(5))]) == 0


# --- chương trình đối chiếu -----------------------------------------------------------------------


def test_against_a_separate_program():
    r = random.Random(20261224)
    kinds = ["REALIZED_PNL"] * 5 + ["COMMISSION"] * 5 + ["FUNDING_FEE"] * 2 \
        + ["TRANSFER"] * 2 + ["INSURANCE_CLEAR", "COMMISSION_REBATE", "LOAI_LA"]
    seen = {"hit": 0, "week": 0, "empty": 0, "moved": 0}
    for _ in range(4000):
        now = MON + timedelta(seconds=r.randrange(7 * 86400))
        span = int((now - MON).total_seconds()) + 1
        spots = [r.randrange(span) for _ in range(r.choice((1, 3, 12)))] + [0]
        spots += [int((oracle.midnight(now) - MON).total_seconds()) + d for d in (-1, 0)]
        raw = []
        for i in range(r.choice((0, 1, 4, 15, 40))):
            kind = r.choice(kinds)
            size = r.choice((1, 10, 60)) if kind != "TRANSFER" else r.choice((5, 100, 700))
            x = D(r.randrange(-size * 10 ** 8, size * 10 ** 8)) / 10 ** 8
            if kind == "COMMISSION":
                x = -abs(x) / 100
            at = MON + timedelta(seconds=max(0, min(r.choice(spots), span - 1)))
            raw.append(income(f"{x:.8f}", kind, at, tranId=i))
        first = oracle.units(str(D(r.randrange(20 * 10 ** 8, 1500 * 10 ** 8)) / 10 ** 8))
        wallet = first + sum(oracle.units(x["income"]) for x in raw)
        times = sorted(MON + timedelta(seconds=r.randrange(-90000, span))
                       for _ in range(r.randrange(4)))
        ps = [profile(str(r.randrange(20, 2000)), at, i + 1,
                      day=str(D(r.randrange(1, 10001)) / 100),
                      week=str(D(r.randrange(1, 10001)) / 100)) for i, at in enumerate(times)]
        got = loss_book(
            Facts(MON, tuple(sorted((parse_income(x) for x in raw), key=lambda x: (x.at, x.key))),
                  D(first) / 10 ** 8, {}, now),
            snap(str(D(wallet) / 10 ** 8)), ps, now)
        for mine, start, percent, key in (
                (got.day, oracle.midnight(now), 500, "daily_loss_percent"),
                (got.week, oracle.monday(now), 1000, "weekly_loss_percent")):
            want = oracle.walk(raw, first, start, percent, [
                (p.at, int(p.paper_capital) * 10 ** 8, int(getattr(p, key) * 100)) for p in ps])
            assert {k: v if isinstance(v, bool) else int(v * 10 ** 8)
                    for k in want for v in (getattr(mine, k),)} == want
            assert mine.start == start
        assert got.unexplained == 0
        seen["hit"] += got.day.hit
        seen["week"] += got.week.hit
        seen["empty"] += not raw
        seen["moved"] += got.week.moved != 0
    assert min(seen.values()) > 200, seen


# --- đọc một dòng (CL-C52) ------------------------------------------------------------------------


@pytest.mark.parametrize("over", [
    {"income": 1.5}, {"income": ""}, {"income": "NaN"}, {"income": "1e30"}, {"income": None},
    {"income": "0.0000000000000000001"}, {"income": "-1000000000000000000"},
    {"tranId": "12"}, {"tranId": None}, {"tranId": True},
    {"time": "1"}, {"time": 0}, {"time": None}, {"time": True}, {"asset": ""}, {"asset": None},
    {"asset": "X" * 21}, {"incomeType": ""}, {"incomeType": 5}, {"incomeType": "X" * 41},
    {"symbol": None}, {"symbol": "X" * 41}, {"tradeId": 5}])
def test_a_row_the_bot_does_not_understand_is_refused(over):
    with pytest.raises(BadData):
        parse_income(income("1", "REALIZED_PNL", NOW) | over)


@pytest.mark.parametrize("over", [
    {"income": "-0.000000000000000001"}, {"income": "-999999999999999999"}, {"time": 1},
    {"asset": "X" * 20}, {"incomeType": "X" * 40}, {"symbol": "X" * 40}, {"tradeId": "1" * 40}])
def test_a_row_right_at_the_edge_is_taken(over):
    assert parse_income(income("1", "REALIZED_PNL", NOW) | over)


def test_a_transfer_has_no_symbol():
    r = parse_income(income("5", "TRANSFER", NOW))
    assert (r.symbol, r.trade_id, r.amount, r.at) == ("", "", 5, NOW)


# --- đọc từ sàn (CL-C53 … CL-C56) -----------------------------------------------------------------


class Rig:
    """Sàn giả → ``AccountFeed`` thật → ``LossBooks`` thật."""

    def __init__(self, store=None, env=TEST, now=NOW):
        self.x = Exchange()
        self.x.now = now
        self.profiles: list | Exception = [profile("9999")]
        self.store, self.env = store, env
        self.boot()

    def boot(self):
        self.feed = self.x.feed(self.env, self.store)
        self.books = LossBooks(self.feed, self._profiles, clock=self.x.clock)
        return self

    def _profiles(self):
        if isinstance(self.profiles, Exception):
            raise self.profiles
        return self.profiles

    def go(self, seconds=0.0) -> LedgerView:
        """Chạy theo đúng nhịp của luồng thật trong chừng này giây."""
        end = self.x.now + timedelta(seconds=seconds)
        while True:
            wait = self.feed.run_once()
            if self.x.now + timedelta(seconds=wait) > end:
                return self.books.view()
            self.x.later(wait)

    def ready(self):
        assert self.go(70).status is St.OK
        return self

    def asked(self) -> int:
        n = self.x.calls.count("/fapi/v1/income")
        self.x.calls.clear()
        return n


def fail(code=500, body=None):
    return httpx.Response(code, json=body or {"code": -1000, "msg": "x"})


def test_first_minute_is_only_getting_ready():
    r = Rig()
    r.x.pay("-7", at=TODAY + H, wallet=False)
    v = r.go(50)
    assert (v.status, v.book, v.problem) == (St.PENDING, None, None)
    v = r.go(20)
    assert v.status is St.OK and v.book.day.realized == -7 and v.book.day.base == 1007
    assert v.book.complete and v.env is TEST


def test_a_loss_is_seen_at_the_next_read():
    r = Rig().ready()
    r.x.later(10)
    r.x.pay("-20")
    r.x.pay("-0.5", "COMMISSION")
    b = r.go().book
    assert (b.day.realized, b.day.fees, b.day.base) == (D("-20.5"), D("-0.5"), 1000) and b.complete


def test_history_is_asked_every_five_minutes_when_nothing_moves():
    r = Rig().ready()
    r.asked()
    r.go(1800)
    assert 5 <= r.asked() <= 7


def test_reading_is_exact_when_the_trade_lands_between_two_calls():
    """Số dư đọc trước, lệnh khớp, rồi mới đọc lịch sử: chưa kết luận gì sai, lần sau tự khớp."""
    r = Rig().ready()
    r.x.later(310)

    def late():
        r.x.answers.clear()
        r.x.pay("-20")
        return None
    r.x.answers["/fapi/v1/income"] = late
    b = r.go().book
    assert b.unexplained == 20 and not b.complete and b.day.realized == -20 and b.day.base == 1000
    r.x.later(10)
    b = r.go().book
    assert b.complete and b.day.realized == -20 and b.day.base == 1000


def test_reading_race_at_the_very_start_does_not_fix_a_wrong_base():
    r = Rig()

    def late():
        r.x.answers.clear()
        r.x.pay("-20")
        return None
    r.x.answers["/fapi/v1/income"] = late
    assert r.go(60).status is St.PENDING  # mốc sai bị bỏ, đếm lại từ đầu
    b = r.go(30).book
    assert b.complete and b.day.base == 1000 and b.day.realized == -20


def test_a_row_the_exchange_writes_late():
    r = Rig().ready()
    r.x.later(10)
    r.x.pay("-20", row=False)
    b = r.go().book
    assert b.unexplained == -20 and b.day.realized == 0 and b.day.base == 980
    r.asked()
    r.go(60)
    assert r.asked() >= 5  # hỏi dày cho tới khi khớp
    r.x.pay("-20", at=r.x.now, wallet=False)
    r.x.later(10)
    b = r.go().book
    assert b.complete and b.day.realized == -20 and b.day.base == 1000


def test_a_row_that_never_comes_is_asked_less_often_and_stays_visible():
    r = Rig().ready()
    r.x.later(10)
    r.x.pay("-20", row=False)
    r.go(300)
    r.asked()
    b = r.go(600).book
    assert b.unexplained == -20 and 9 <= r.asked() <= 11


def test_failed_reads_back_off_and_keep_the_last_numbers():
    r = Rig().ready()
    r.x.answers["/fapi/v1/income"] = fail()
    r.x.later(10)
    r.x.pay("-20")
    v = r.go()
    # Chưa đọc được lịch sử, nhưng số dư đã đổi: nói là đang thiếu.
    assert v.status is St.OK and v.problem is P.NETWORK and v.book.unexplained == -20
    r.asked()
    r.go(840)
    assert r.asked() <= 8
    v = r.go(120)
    assert (v.status, v.book, v.problem) == (St.UNREADABLE, None, P.NETWORK)
    r.x.answers.clear()
    v = r.go(320)
    assert v.status is St.OK and v.problem is None and v.book.day.realized == -20


def test_history_failing_never_costs_the_account_itself():
    r = Rig()
    r.x.answers["/fapi/v1/income"] = lambda: httpx.Response(200, json={"code": 1})
    r.x.risks = [risk()]
    v = r.go(120)
    assert (v.status, v.problem) == (St.UNREADABLE, P.BAD_DATA)
    assert r.feed.view().status is St.OK and r.feed.view().problem is None


def test_unreadable_account_hides_the_ledger_too():
    r = Rig().ready()
    r.x.answers["/fapi/v3/account"] = fail()
    v = r.go(120)
    assert (v.status, v.book, v.problem) == (St.UNREADABLE, None, P.NETWORK)


def test_unsafe_key_reads_no_history():
    r = Rig(env=MAIN)
    r.x.key["enableWithdrawals"] = True
    assert r.go(60).status is St.KEY_UNSAFE and r.asked() == 0


def test_more_than_a_thousand_rows():
    r = Rig()
    for i in range(2500):  # nhiều dòng cùng giây, cắt ngang cả ranh giới trang
        r.x.pay("-0.01", "COMMISSION", at=TODAY + timedelta(seconds=i // 7), wallet=False)
    r.asked()
    b = r.go(100).book
    assert b.day.realized == D("-25.00") and b.complete


def test_too_many_rows_are_refused_not_cut():
    r = Rig()
    r.x.incomes = [income("-0.01", "COMMISSION", TODAY + timedelta(seconds=i), tranId=i)
                   for i in range(5100)]
    v = r.go(120)
    assert (v.status, v.book, v.problem) == (St.UNREADABLE, None, P.TOO_MANY)


def test_a_full_page_in_one_second_does_not_loop():
    r = Rig()
    r.x.incomes = [income("-0.01", "COMMISSION", TODAY, tranId=i) for i in range(1200)]
    r.asked()
    assert r.go().problem is P.TOO_MANY and r.asked() == 2


def test_repeated_rows_count_once():
    r = Rig()
    r.x.pay("-20", at=TODAY + H, wallet=False)
    r.x.incomes += [dict(r.x.incomes[0]), dict(r.x.incomes[0])]
    assert r.go(70).book.day.realized == -20


def test_same_id_with_different_content_is_refused():
    r = Rig()
    r.x.pay("-20", at=TODAY + H, wallet=False)
    r.x.incomes.append(r.x.incomes[0] | {"income": "-21"})
    assert (r.go(70).status, r.books.view().problem) == (St.UNREADABLE, P.BAD_DATA)


def test_profit_and_fee_of_one_trade_share_an_id():
    """Gọi thật 24/12: cùng ``tranId``, khác loại."""
    r = Rig()
    r.x.incomes = [income("-20", "REALIZED_PNL", TODAY), income("-1", "COMMISSION", TODAY)]
    assert r.go(70).book.day.realized == -21


def test_rows_outside_the_asked_range_are_refused():
    r = Rig()
    r.x.answers["/fapi/v1/income"] = lambda: httpx.Response(
        200, json=[income("-20", "REALIZED_PNL", MON - SEC)])
    assert r.go(70).problem is P.BAD_DATA


def test_going_into_a_new_week():
    r = Rig(now=MON + 7 * DAY - 2 * MIN)
    r.x.pay("-90", wallet=False)
    r.ready()
    assert r.books.view().book.week.realized == -90
    while r.x.now < MON + 7 * DAY:
        r.x.later(r.feed.run_once())
    b = r.go().book  # vài giây đầu tuần vẫn có sổ, không có quãng trống
    assert (b.week.realized, b.week.base) == (0, 1000) and b.week.start == MON + 7 * DAY
    r.x.pay("-5", "FUNDING_FEE")
    b = r.go(90).book
    assert (b.week.realized, b.week.base) == (-5, 1000) and b.complete


def test_clock_going_back_over_monday_gives_no_numbers():
    r = Rig(now=MON + 7 * DAY).ready()
    r.x.later(-120)
    assert r.books.view().book is None


def test_bnb_fee_is_priced_and_a_lost_price_keeps_the_last_one():
    r = Rig()
    r.x.prices["BNBUSDT"] = "600"
    r.x.pay("-0.01", "COMMISSION", asset="BNB", at=TODAY + H)
    assert r.go(70).book.day.fees == -6
    r.x.answers["/fapi/v1/premiumIndex"] = fail()
    assert r.go(600).book.day.fees == -6
    fresh = Rig()
    fresh.x.answers["/fapi/v1/premiumIndex"] = fail(400, {"code": -1121, "msg": "x"})
    fresh.x.pay("-0.01", "COMMISSION", asset="BNB", at=TODAY + H)
    b = fresh.go(70).book
    assert b.unpriced == ("BNB",) and b.day.fees == 0


@pytest.mark.parametrize("price,fees,unpriced", [("0.5", "-0.005", ()), ("0", "0", ("FDUSD",)),
                                                 ("-1", "0", ("FDUSD",))])
def test_only_a_real_price_is_used(price, fees, unpriced):
    r = Rig()
    r.x.prices["FDUSDUSDT"] = price
    r.x.pay("-0.01", "COMMISSION", asset="FDUSD", at=TODAY + H)
    b = r.go(70).book
    assert (b.day.fees, b.unpriced) == (D(fees), unpriced)


def test_rows_on_the_very_first_moment_of_the_week():
    r = Rig()
    r.x.pay("-7", at=MON, wallet=False)
    assert r.go(70).book.week.realized == -7


def test_no_price_is_asked_for_a_transfer():
    r = Rig()
    r.x.pay("5", "TRANSFER", asset="BNB", at=TODAY + H)
    b = r.go(70).book
    assert b.complete and "/fapi/v1/premiumIndex" not in r.x.calls


def test_a_ban_while_asking_the_price_stops_there():
    r = Rig()
    r.x.pay("-0.01", "COMMISSION", asset="BNB", at=TODAY + H)
    r.x.answers["/fapi/v1/premiumIndex"] = fail(418)
    v = r.go()
    assert v.problem is P.IP_BANNED and v.book is None


def test_unreadable_profile_uses_the_last_one(caplog):
    r = Rig().ready()
    r.profiles = [profile("500")]
    assert r.books.view().book.day.base == 500
    r.profiles = RuntimeError("x")
    with caplog.at_level(logging.WARNING, "crypto_trading.account"):
        for _ in range(3):
            assert r.books.view().book.day.base == 500
            # Test khác có thể đã bật log của phần gọi sàn: chỉ đếm log của phần này.
            assert [x.name for x in caplog.records].count("crypto_trading.account") == 1


def test_logs_carry_codes_only(caplog):
    r = Rig()
    r.x.answers["/fapi/v1/income"] = lambda: httpx.Response(
        200, json=[income("-123.45", "REALIZED_PNL", TODAY) | {"asset": ""}])
    with caplog.at_level(logging.INFO):
        r.go(60)
        r.x.answers.clear()
        r.go(400)
    said = [x for x in caplog.records if x.name == "crypto_trading.account"]
    assert [x.getMessage() for x in said] == ["chưa đọc được lịch sử lãi lỗ",
                                              "đọc lại được lịch sử lãi lỗ"]
    assert "123.45" not in caplog.text and "K" * 64 not in caplog.text


# --- đúng từng mốc thời gian ----------------------------------------------------------------------


class Ticks:
    """Gọi ``update`` mỗi giây, ghi lại giây nào bot hỏi sàn."""

    def __init__(self, store=None):
        self.x = Exchange()
        self.x.now, self.t0 = NOW, NOW
        feed = self.x.feed(TEST, store)
        self.f, self.sync = feed._income, feed._fapi.sync_time
        self.wallet = D(1000)

    def asked(self, until: int) -> list[int]:
        out = []
        while (t := int((self.x.now - self.t0).total_seconds())) <= until:
            self.sync()
            self.x.calls.clear()
            used = self.f.update(snap(self.wallet, at=self.x.now))
            assert used == 30 * len(self.x.calls)
            if self.x.calls:
                out.append(t)
            self.x.later(1)
        return out


def test_schedule_while_settling_then_every_five_minutes():
    r = Ticks()
    assert r.asked(59) == [0, 10, 20, 30, 40, 50] and r.f.facts() == (None, None)
    assert r.asked(700) == [60, 360, 660] and r.f.facts()[0].opening == 1000


def test_schedule_when_the_numbers_do_not_match():
    r = Ticks()
    r.asked(100)
    r.t0, r.wallet = r.x.now, D(980)
    # Ngay khi số dư đổi, rồi 10 giây một lần đủ 12 lượt, rồi mỗi phút.
    assert r.asked(310) == [*range(0, 121, 10), 180, 240, 300]
    r.t0, r.wallet = r.x.now, D(970)  # số dư đổi nữa: hỏi dày lại từ đầu
    assert r.asked(130) == list(range(0, 121, 10))


def test_schedule_when_the_exchange_fails():
    r = Ticks()
    r.x.answers["/fapi/v1/income"] = fail()
    assert r.asked(1300) == [0, 10, 30, 70, 150, 310, 610, 910, 1210]
    r.wallet = D(900)  # số dư đổi cũng không hỏi dồn
    assert r.asked(1509) == []
    r.x.answers.clear()
    assert r.asked(1510) == [1510]
    r.x.answers["/fapi/v1/income"] = fail()
    r.t0 = r.x.now
    assert r.asked(40)[:3] == [9, 19, 39]  # đọc được một lần là đếm lại từ đầu


@pytest.mark.parametrize("first", [990, 1010])
def test_settling_starts_over_when_the_numbers_move(first):
    r = Ticks()
    r.wallet = D(first)
    r.asked(30)
    r.wallet = D(1000)
    r.asked(90)
    assert r.f.facts()[0] is None
    r.asked(91)
    assert r.f.facts()[0].opening == 1000


def test_numbers_expire_after_exactly_fifteen_minutes():
    r = Ticks()
    r.asked(60)
    at = r.f.facts()[0].read_at
    r.x.now = at + 15 * MIN
    assert r.f.facts()[0] is not None
    r.x.now = at + 15 * MIN + timedelta(milliseconds=1)
    assert r.f.facts()[0] is None
    r.x.now = at
    assert r.f.facts()[0] is not None
    r.x.now = at - timedelta(milliseconds=1)
    assert r.f.facts()[0] is None


def test_saving_is_retried_every_five_minutes():
    tried = []
    r = Ticks(Broken(lambda: tried.append(int((r.x.now - NOW).total_seconds()))))
    r.asked(1300)
    assert tried == [0, 360, 660, 960, 1260]


def test_oldest_row_that_is_saved():
    r = Rig(MemStore())
    edge = NOW.replace(hour=0, minute=0, second=0, microsecond=0) - 89 * DAY
    r.x.pay("-1", at=edge - timedelta(milliseconds=1), wallet=False)
    r.x.pay("-2", at=edge, wallet=False)
    r.go(30)
    assert [x.amount for x in saved(r.store)] == [-2]


def test_rows_already_saved_are_not_sent_again():
    r = Rig(MemStore())
    r.x.pay("-1", at=TODAY + H, wallet=False)
    sent = []
    add = r.store.add
    r.store.add = lambda env, account, rows: (sent.append(len(rows)), add(env, account, rows))
    r.go(20)
    assert sent == [0, 1, 0]  # các tuần trước, rồi tuần này, rồi không có gì mới
    r.x.pay("-2")
    r.go()
    assert sent[-1] == 1 and len(saved(r.store)) == 2


def test_never_asks_further_back_than_the_exchange_keeps():
    r = Rig(MemStore())
    r.store.add(TEST, income_mod.account_id(KEYS), [
        parse_income(income("-9", "REALIZED_PNL", NOW - 200 * DAY))])
    r.x.pay("-1", at=NOW - 100 * DAY, wallet=False)
    r.go(30)
    assert [x.amount for x in saved(r.store)] == [-9]


def test_going_back_one_day_catches_a_row_written_late():
    r = Rig(MemStore(), now=MON - 10 * DAY)
    r.x.pay("-1")
    r.go(30)
    late = r.x.now
    r.x.now = NOW
    r.x.pay("-2", at=late - DAY + MIN)
    r.x.pay("-3", at=late - DAY - H)  # trễ hơn một ngày thì chịu, không giả vờ là có
    r.boot().go(30)
    assert [x.amount for x in saved(r.store)] == [-2, -1]


def test_unknown_kind_at_the_first_moment_of_the_week():
    b = book([pnl("1", MON, "LOAI_LA")])
    assert b.unknown_kinds == ("LOAI_LA",)
    b = book([pnl("1", MON - SEC, "LOAI_LA")], start=MON - 7 * DAY)
    assert b.unknown_kinds == ()


# --- cất vào DB (CL-C57) --------------------------------------------------------------------------


class MemStore:
    """Như ``IncomeStore`` nhưng trong bộ nhớ."""

    def __init__(self):
        self.kept: dict = {}

    def add(self, env, account, rows):
        for r in rows:
            self.kept.setdefault((env, account, r.key), r)

    def rows(self, env, account, since):
        return sorted((r for (e, a, _), r in self.kept.items()
                       if (e, a) == (env, account) and r.at >= since), key=lambda r: r.at)

    def last_at(self, env, account):
        return max((r.at for (e, a, _), r in self.kept.items() if (e, a) == (env, account)),
                   default=None)


@pytest.fixture(params=["mem", "pg"])
def store(request):
    return MemStore() if request.param == "mem" \
        else IncomeStore(request.getfixturevalue("pg_repo"))


def saved(store, env=TEST):
    return store.rows(env, income_mod.account_id(KEYS), OLD - 365 * DAY)


def test_three_months_are_saved_once(store):
    r = Rig(store)
    for days in (100, 80, 30, 9):
        r.x.pay("-1.23456789", at=NOW - days * DAY, wallet=False)
    r.x.pay("-0.00000001", "COMMISSION", asset="BNB", at=TODAY + H, wallet=False)
    r.ready().go(700)
    got = saved(store)
    assert [x.at for x in got] == [NOW - 80 * DAY, NOW - 30 * DAY, NOW - 9 * DAY, TODAY + H]
    assert got[0].amount == D("-1.23456789") and got[-1].asset == "BNB"
    r.boot().ready()  # khởi động lại: không ghi trùng
    r.go(700)
    assert saved(store) == got


def test_app_off_for_days_fills_the_hole(store):
    r = Rig(store, now=MON - 10 * DAY)
    r.x.pay("-1")
    r.ready()
    for d in (8, 5, 2):  # app tắt, sàn vẫn ghi
        r.x.pay(f"-{d}", at=MON - d * DAY)
    r.x.now = NOW
    r.x.pay("-20")
    r.boot().ready()
    r.go(700)
    assert [x.amount for x in saved(store)] == [-1, -8, -5, -2, -20]


def test_stopping_half_way_through_old_rows_loses_nothing(store):
    r = Rig(store)
    r.x.incomes = [income("-0.01", "COMMISSION", NOW - 60 * DAY + timedelta(seconds=i // 3),
                          tranId=i) for i in range(4500)]
    r.x.pay("-20", at=TODAY + H, wallet=False)
    r.go()
    half = saved(store)
    assert 1900 < len(half) < 2001 and half[-1].at < MON  # tuần này chưa được ghi trước
    r.boot().ready()
    r.go(1200)
    assert len(saved(store)) == 4501


def test_last_week_is_read_again_when_the_week_turns(store):
    """Dòng sàn ghi trễ sát thứ Hai vẫn được cất."""
    r = Rig(store, now=MON + 7 * DAY - 10 * MIN).ready()
    r.x.now = MON + 7 * DAY + MIN
    r.x.pay("-3", at=MON + 7 * DAY - SEC)
    r.go(120)
    assert [x.amount for x in saved(store)] == [-3]


class Broken(MemStore):
    down = True

    def __init__(self, tried=lambda: None):
        super().__init__()
        self.tried = tried

    def add(self, *a):
        self.tried()
        if self.down:
            raise RuntimeError("đĩa đầy")
        super().add(*a)


def test_database_trouble_does_not_touch_the_numbers(caplog):
    store = Broken()
    r = Rig(store)
    r.x.pay("-20", at=TODAY + H, wallet=False)
    with caplog.at_level(logging.WARNING, "crypto_trading.account"):
        assert r.go(900).book.day.realized == -20
    said = [x.getMessage() for x in caplog.records if x.name == "crypto_trading.account"]
    assert said == ["chưa cất được lịch sử lãi lỗ"]
    store.down = False
    r.go(700)
    assert len(saved(store)) == 1


def test_two_keys_and_two_places_do_not_mix(pg_repo):
    s = IncomeStore(pg_repo)
    a = parse_income(income("1", "REALIZED_PNL", NOW))
    s.add(TEST, "a", [a, a])
    s.add(TEST, "b", [a])
    s.add(MAIN, "a", [a])
    s.add(TEST, "a", [])
    assert s.rows(TEST, "a", NOW) == s.rows(TEST, "b", NOW) == s.rows(MAIN, "a", NOW) == [a]
    assert s.rows(TEST, "a", NOW + SEC) == [] and s.last_at(TEST, "c") is None
    assert s.last_at(TEST, "a") == NOW


def test_the_key_itself_is_not_stored():
    got = income_mod.account_id(KEYS)
    assert len(got) == 16 and "K" not in got and got == income_mod.account_id(KEYS)


# --- API (CL-C60) ---------------------------------------------------------------------------------


@pytest.mark.parametrize("env", [MAIN, TEST])
def test_api_shows_the_ledger_and_fills_the_check(db, cfg, env):  # noqa: F811
    x = Exchange()
    x.now = NOW
    x.risks = [risk()]
    feed = x.feed(env)
    app = create_app(db, cfg, binance_env=TEST, disk_paths=(), account=feed,
                     account_setup=AccountSetup.READY, clock=x.clock)
    client = TestClient(app, base_url=URL, headers={"Origin": URL})
    assert client.get("/api/account/ledger").status_code == 401
    login(client)
    assert client.get("/api/account/ledger").json()["status"] == "PENDING"
    RiskProfileStore(db).save(RiskSettings(
        paper_capital=500, risk_percent=2, max_leverage=30, daily_loss_percent=5,
        weekly_loss_percent=10), after=0, at=OLD, actor="user")
    for _ in range(8):
        feed.run_once()
        x.later(10)
    x.pay("-20")
    feed.run_once()
    v = client.get("/api/account/ledger").json()
    b = v["book"]
    assert (v["status"], v["env"], D(b["capital"]), D(b["equity"])) == ("OK", env.value, 500, 500)
    assert (D(b["day"]["realized"]), D(b["day"]["limit"]), D(b["floating"])) \
        == (-20, 25, D("-3.64"))
    body = {"symbol": "ETHUSDT", "side": "LONG", "entry": "1550", "stop": "1500"}
    r = client.post("/api/risk/check", json=body)
    assert r.status_code == 200, r.text
    got = r.json()["check"]
    left = {"NO_OPEN_RISK", "NO_LOST_TODAY", "NO_LOST_WEEK"} & {f["code"] for f in got["unchecked"]}
    if env is MAIN:
        # Lệnh đang mở không có SL: mất hết ký quỹ 31,35, quá mức tổng 10 → cảnh báo.
        assert got["account_at"] is not None and not left and D(got["room"]) == 10
        (f,) = [f for f in got["warned"] if f["code"] == "CAP_OPEN"]
        assert (D(f["limit"]), D(f["left"])) == (10, 0) and got["verdict"] != "CLEAR"
    else:  # tài khoản thử không nói gì về tiền thật
        assert got["account_at"] is None and len(left) == 3


def test_api_without_a_key(db, cfg):  # noqa: F811
    client = TestClient(create_app(db, cfg, binance_env=TEST, disk_paths=()),
                        base_url=URL, headers={"Origin": URL})
    login(client)
    assert client.get("/api/account/ledger").json() == {
        "status": "OFF", "env": None, "problem": None, "book": None}
