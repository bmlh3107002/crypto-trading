"""MAN-01: kiểm lệnh người dùng sắp tự đặt. Số chuẩn là phép tính tay ghi trong test và chương trình
đối chiếu viết riêng ``check_oracle.py``."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING
from decimal import Decimal as D
from fractions import Fraction

import pytest
from pydantic import ValidationError

from crypto_trading.common.enums import EconomicEvent, Side
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.account_ledger import LossBook, LossPeriod
from crypto_trading.contracts.risk_ledger import Cap
from crypto_trading.contracts.risk_profile import RiskSettings
from crypto_trading.risk.check import (
    CheckFacts,
    Finding,
    TradeCheck,
    TradeToCheck,
    Verdict,
    check,
    rooms,
)
from crypto_trading.safety.entry_gate import BlockReason, ComingBlock, EntryBlock
from tests import check_oracle
from tests.test_market_facts import rules as real_rules

LONG, SHORT = Side.LONG, Side.SHORT
R = BlockReason
#: Thứ Tư. Ngày hết lúc 0:00 UTC thứ Năm, tuần hết lúc 0:00 UTC thứ Hai 28/12.
NOW = datetime(2026, 12, 23, 6, 30, tzinfo=UTC)
ETH = "ETHUSDT"
NONE = {"open_risk": D(0), "lost_today": D(0), "lost_week": D(0)}


def idea(**over) -> TradeToCheck:
    base = {"symbol": ETH, "side": LONG, "entry": D(1550), "stop": D(1500)} | NONE
    return TradeToCheck(**base | {k: D(v) if isinstance(v, str) and k not in ("symbol", "side")
                                  else v for k, v in over.items()})


def settings(capital="1000", risk="2", lev=30, day="5", week="10") -> RiskSettings:
    return RiskSettings(paper_capital=D(capital), risk_percent=D(risk), max_leverage=lev,
                        daily_loss_percent=D(day), weekly_loss_percent=D(week))


def facts(symbol=ETH, **over) -> CheckFacts:
    base = CheckFacts(profile=settings(), rules=real_rules(symbol=symbol), rules_fresh=True,
                      table=WEB_TABLES[symbol], mark=D(1550), blocks=(), coming=())
    return replace(base, **over)


def run(f: CheckFacts | None = None, **over) -> TradeCheck:
    t = idea(**over)
    return check(t, f or facts(t.symbol, mark=t.entry), now=NOW)


def codes(found) -> list[str]:
    return [x.code for x in found]


# --- số tính tay ----------------------------------------------------------------------------------


def test_long_by_hand():  # CL-C01
    # Khớp xấu nhất 1.550,31; SL khớp 1.498,5. Lỗ 1 ETH: 51,81 + 0,0005 × 3.048,81 + 0,001 ×
    #   1.550,31 = 54,884715. Được lỗ 20 → 0,364 ETH, lỗ 19,97803626.
    # Giá trị 0,364 × 1.550,31 = 564,31284. x18: ký quỹ 31,3507; trừ funding 0,5643 còn 30,7864.
    #   Thanh lý (564,31284 − 30,7864) / (0,364 × 0,996) = 1.471,618. Cách 78,69 ≥ 1,5 × 50,31.
    #   x19 còn 29,1365: thanh lý 1.476,17, cách 74,14 < 75,465.
    c = run()
    assert (c.verdict, c.blocked, c.unchecked) == (Verdict.CLEAR, (), ())
    o = c.order
    assert (o.qty, o.leverage, o.notional, o.loss_at_stop) == (
        D("0.364"), 18, D("564.31284"), D("19.97803626"))
    assert o.margin.quantize(D("0.0001")) == D("31.3507")
    assert o.liquidation.quantize(D("0.001")) == D("1471.618")
    assert c.costs_at_stop == D("1.77803626")  # 19,97803626 − 0,364 × 50
    assert (c.capital, c.room, c.max_leverage, c.warned) == (1000, 20, 30, ())
    assert (c.at, c.expires_at) == (NOW, NOW + timedelta(minutes=1))


def test_short_by_hand():  # CL-C01
    # Khớp xấu nhất 1.549,69; SL 1.600 khớp 1.601,6. Lỗ 1 ETH: 51,91 + 0,0005 × 3.151,29 +
    #   1,6016 = 55,087245 → 0,363 ETH, lỗ 19,996669935.
    c = run(side=SHORT, stop="1600")
    assert (c.order.qty, c.order.loss_at_stop) == (D("0.363"), D("19.996669935"))
    assert c.verdict is Verdict.CLEAR and c.order.liquidation > 1600


def test_the_users_own_numbers_by_hand():  # CL-C74, DEC-87
    # Vốn 100, lỗ 15 %, x50, SL cách 0,5 %. Khớp xấu nhất 1.550,31; SL khớp 1.540,70775. Lỗ 1 ETH:
    #   9,60225 + 0,0005 × 3.091,01775 + 1,55031 = 12,698068875 → 15 / 12,698… = 1,181 ETH.
    # Ký quỹ x50: 1,181 × 1.550,31 / 50 = 36,6183222. Thanh lý (1.830,91611 − 36,6183222 +
    #   1,83091611) / (1,181 × 0,996) = 1.526,96, cách 23,3 ≥ 1,5 × 8,06.
    mine = settings("100", "15", 50, day="30", week="70")
    c = run(facts(profile=mine), stop="1542.25")
    assert (c.verdict, c.warned, c.capital, c.room, c.max_leverage) == (
        Verdict.CLEAR, (), 100, 15, 50)
    o = c.order
    assert (o.qty, o.leverage, o.notional, o.margin) == (
        D("1.181"), 50, D("1830.91611"), D("36.6183222"))
    assert o.loss_at_stop == D("14.996419341375") and o.liquidation.quantize(D("0.01")) == D(
        "1526.96")
    # Thua một lệnh: vốn còn 85 → 12,75; ngày còn 30 − 15 = 15, vẫn trong mức.
    c = run(facts(profile=mine), stop="1542.25", lost_today="15", lost_week="15")
    assert (c.capital, c.room, c.warned) == (85, D("12.75"), ())
    # Thua hai lệnh: ngày chỉ còn 2,25. Khối lượng vẫn theo 15 % của vốn còn lại, kèm cảnh báo.
    c = run(facts(profile=mine), stop="1542.25", lost_today="27.75", lost_week="27.75")
    assert (c.verdict, c.capital, c.room, codes(c.warned)) == (
        Verdict.WARNED, D("72.25"), D("10.8375"), ["CAP_DAY"])
    assert c.warned[0].left == D("2.25") and c.order.loss_at_stop > 10


def test_a_broken_rule_outranks_missing_data_and_warnings():  # CL-C11
    c = run(facts(mark=None), stop="1600", lost_today="50", lost_week="50")
    assert c.blocked and c.unchecked and c.warned and c.verdict is Verdict.BLOCKED
    c = run(facts(mark=None), lost_today="50", lost_week="50")
    assert not c.blocked and c.unchecked and c.warned and c.verdict is Verdict.INCOMPLETE


def test_no_money_left_is_a_broken_rule_even_without_the_filters():  # CL-C04
    c = run(facts(rules=None), lost_today="1000", lost_week="1000")
    assert codes(c.blocked) == ["CAP_PER_TRADE"] and c.verdict is Verdict.BLOCKED
    assert (c.order, c.room, c.capital) == (None, 0, 0)


def test_a_far_stop_lowers_the_leverage_not_the_size():  # DEC-34, DEC-35
    near, far = (run(facts(profile=settings("100", "15", 50)), stop=x) for x in ("1542.25", "1500"))
    assert (near.order.leverage, far.order.leverage) == (50, 18) and far.max_leverage == 50
    assert far.order.loss_at_stop > D("14.9")


def test_near_the_daily_limit_only_warns():  # CL-C09, DEC-87
    # Vốn 1.000 nhập vừa xong hay từ sáng đều không rõ: coi như từ sáng. Lỗ hôm nay 45 → vốn còn
    # 955, mỗi lệnh 19,1 → 0,348 ETH, lỗ 19,09988082; mức ngày chỉ còn 50 − 45 = 5.
    c = run(lost_today="45", lost_week="45")
    assert (c.room, c.order.qty, c.verdict) == (D("19.1"), D("0.348"), Verdict.WARNED)
    assert c.warned == (Finding(code="CAP_DAY", limit=D(50), left=D(5), need=D("19.09988082"),
                                until=datetime(2026, 12, 24, tzinfo=UTC)),)
    assert not c.blocked and not c.unchecked


def test_open_orders_only_warn():  # CL-C09, DEC-87
    c = run(open_risk="12")
    assert c.order == run().order and c.verdict is Verdict.WARNED
    assert c.warned == (Finding(code="CAP_OPEN", limit=D(20), left=D(8),
                                need=D("19.97803626")),)
    # Vừa khít thì không cảnh báo, hơn một chút thì có.
    assert run(open_risk="0.02196374").verdict is Verdict.CLEAR
    assert codes(run(open_risk="0.02196375").warned) == ["CAP_OPEN"]


def test_limits_reached_are_never_clear():  # CL-C09
    c = run(lost_today="50", lost_week="50")
    assert (codes(c.warned), c.verdict, c.room) == (["CAP_DAY"], Verdict.WARNED, 19)
    f = c.warned[0]
    assert (f.limit, f.left, f.until) == (50, 0, datetime(2026, 12, 24, tzinfo=UTC))
    assert f.need == c.order.loss_at_stop
    c = run(lost_today="0", lost_week="100")
    assert codes(c.warned) == ["CAP_WEEK"]
    f = c.warned[0]
    assert (f.limit, f.left, f.until) == (100, 0, datetime(2026, 12, 28, tzinfo=UTC))
    # Chạm cả ba mức một lúc thì nêu cả ba, kể cả khi không tính được lệnh.
    for over in ({}, {"stop": "1600"}):
        c = run(open_risk="50", lost_today="60", lost_week="100", **over)
        assert codes(c.warned) == ["CAP_OPEN", "CAP_DAY", "CAP_WEEK"]
        assert (c.order is None) == bool(over) and {f.left for f in c.warned} == {0}


def test_limits_follow_the_users_numbers():  # DEC-87
    f = facts(profile=settings(risk="4", day="6", week="7"))
    _, caps = rooms(f.profile, idea(), NOW)
    assert [(c.cap, c.limit) for c in caps] == [
        (Cap.PER_TRADE, 40), (Cap.OPEN, 40), (Cap.DAY, 60), (Cap.WEEK, 70)]
    assert codes(run(f, lost_today="20", lost_week="20").warned) == []
    assert codes(run(f, lost_today="24", lost_week="24").warned) == ["CAP_DAY"]
    assert codes(run(f, lost_week="35").warned) == ["CAP_WEEK"]


def test_capital_too_small_blames_only_the_capital():  # CL-C04
    # Lệnh nhỏ nhất: 20 / (1.550 × 0,9998) = 0,012906 → 0,013 ETH, lỗ 0,713501295.
    c = run(facts(profile=settings("30")))
    assert codes(c.blocked) == ["CAP_PER_TRADE"] and c.order is None and c.warned == ()
    assert (c.blocked[0].left, c.blocked[0].need) == (D("0.6"), D("0.713501295"))
    assert run(facts(profile=settings("35.68"))).order.qty == D("0.013")
    # Lỗ hết sạch vốn.
    c = run(lost_today="1000", lost_week="1000")
    assert "CAP_PER_TRADE" in codes(c.blocked) and c.room == 0


@pytest.mark.parametrize(("today", "week", "per_trade", "day", "week_left"), [
    # Lỗ đều trong tuần: vốn còn 940, sáng nay 960 → 48 − 20; đầu tuần 1.000 → 100 − 60.
    ("20", "60", "18.8", "28", "40"),
    # Đầu tuần lãi 30, hôm nay lỗ 40: đầu tuần 970 → 97 − 10; sáng nay 1.000 → 50 − 40.
    ("40", "10", "19.2", "10", "87"),
])
def test_unknown_capital_date_gives_the_smallest_order(today, week, per_trade, day, week_left):
    # CL-C10, DEC-73
    equity, caps = rooms(settings(), idea(lost_today=today, lost_week=week), NOW)
    left = {c.cap: c.left for c in caps}
    assert left == {Cap.PER_TRADE: D(per_trade), Cap.OPEN: D(per_trade), Cap.DAY: D(day),
                    Cap.WEEK: D(week_left)}
    assert equity == D(per_trade) * 50


def test_blank_week_counts_at_least_today():
    _, caps = rooms(settings(), idea(lost_today="45", lost_week=None), NOW)
    assert {c.cap: c.left for c in caps}[Cap.WEEK] == 55


def test_room_is_rounded_down_and_never_negative():
    # (1.000 − 0,00000001) × 2 % = 19,9999999998.
    assert run(lost_today="0.00000001", lost_week="0.00000001").room == D("19.99999999")
    c = run(lost_today="1200", lost_week="1200", open_risk="5")
    assert codes(c.blocked) == ["CAP_PER_TRADE"]
    assert codes(c.warned) == ["CAP_OPEN", "CAP_DAY", "CAP_WEEK"]
    assert [f.limit for f in c.blocked + c.warned] == [0, 0, 50, 100]
    assert {f.left for f in c.blocked + c.warned} == {0}


# --- chưa kiểm đủ ---------------------------------------------------------------------------------


def test_blank_boxes_are_unknown_not_zero():  # CL-C08
    blank = run(open_risk=None, lost_today=None, lost_week=None)
    assert blank.verdict is Verdict.INCOMPLETE and blank.order == run().order
    assert codes(blank.unchecked) == ["NO_OPEN_RISK", "NO_LOST_TODAY", "NO_LOST_WEEK"]
    for key, code in (("open_risk", "NO_OPEN_RISK"), ("lost_today", "NO_LOST_TODAY"),
                      ("lost_week", "NO_LOST_WEEK")):
        assert codes(run(**{key: None}).unchecked) == [code]
    # Khai hôm nay mà bỏ trống tuần: tuần này ít nhất phải tính như đã lỗ chừng đó.
    assert run(lost_today="45", lost_week=None).order == run(lost_today="45",
                                                             lost_week="45").order
    # Bỏ trống mà đã vượt mức khác thì vẫn nêu mức đó, nhưng kết luận là chưa kiểm đủ.
    c = run(lost_today="60", lost_week=None)
    assert (codes(c.warned), c.verdict) == (["CAP_DAY"], Verdict.INCOMPLETE)


def test_no_profile_gives_no_numbers_but_still_checks():  # CL-C06
    f = facts(profile=None)
    c = run(f)
    assert (c.verdict, c.order, c.capital, c.room, c.max_leverage, c.warned) == (
        Verdict.INCOMPLETE, None, None, None, None, ())
    assert codes(c.unchecked) == ["NO_PROFILE"]
    assert codes(run(f, stop="1500.005").blocked) == ["STOP_OFF_TICK"]
    assert codes(run(f, stop="1600").blocked) == ["STOP_WRONG_SIDE"]


def test_missing_data_is_never_clear():  # CL-C05
    for over, code in (({"rules": None}, "NO_RULES"), ({"rules_fresh": False}, "RULES_OLD"),
                       ({"mark": None}, "PRICE_STALE"), ({"coming": None}, "GATE_ERROR")):
        c = run(facts(**over))
        assert (c.verdict, codes(c.unchecked)) == (Verdict.INCOMPLETE, [code])
        assert (c.order is None) == (code == "NO_RULES")
    # Không có bộ lọc vẫn thấy SL sai phía và mức lỗ đã chạm.
    for stop in ("1600", "1550"):
        c = run(facts(rules=None), stop=stop, lost_today="50", lost_week="50")
        assert (codes(c.blocked), codes(c.warned)) == (["STOP_WRONG_SIDE"], ["CAP_DAY"])


def test_same_gap_is_named_once():
    c = run(facts(mark=None, coming=None, blocks=[EntryBlock(R.PRICE_STALE, ETH),
                                                  EntryBlock(R.GATE_ERROR)]))
    assert codes(c.unchecked) == ["PRICE_STALE", "GATE_ERROR"]


UNKNOWN = {"CALENDAR_UNKNOWN", "FED_NEWS_UNKNOWN", "MAINTENANCE_UNKNOWN", "PRICE_STALE",
           "GATE_ERROR"}
SKIPPED = {"PAIR_UNUSABLE", "DELIST", "CANDLES_BAD"}  # CL-C14


@pytest.mark.parametrize("reason", list(R))
def test_every_gate_reason_goes_to_the_right_place(reason):  # CL-C07
    until = NOW + timedelta(minutes=9)
    b = EntryBlock(reason, None, EconomicEvent.CPI, until)
    c = run(facts(blocks=[b]))
    want = Finding(code=reason.value, event=EconomicEvent.CPI, until=until)
    if reason.value in SKIPPED:
        assert c.verdict is Verdict.CLEAR
    elif reason.value in UNKNOWN:
        assert (c.blocked, c.unchecked) == ((), (want,))
    else:
        assert (c.blocked, c.unchecked) == ((want,), ())
    assert c.order is not None  # số vẫn hiện để người dùng chuẩn bị


def test_blocks_of_the_other_pair_do_not_count():
    f = facts(blocks=[EntryBlock(R.FUNDING_HIGH, "BTCUSDT"), EntryBlock(R.SPREAD_WIDE, ETH)])
    assert codes(run(f).blocked) == ["SPREAD_WIDE"]


def test_coming_blocks_are_only_a_note():  # CL-C07
    at = NOW + timedelta(minutes=5)
    c = run(facts(coming=[ComingBlock(R.CALENDAR_HIGH, EconomicEvent.CPI, at,
                                      at + timedelta(minutes=30))]))
    assert c.verdict is Verdict.CLEAR
    assert [(x.code, x.event, x.start, x.end) for x in c.coming] == [
        ("CALENDAR_HIGH", EconomicEvent.CPI, at, at + timedelta(minutes=30))]


# --- giá gõ nhầm, SL ------------------------------------------------------------------------------


@pytest.mark.parametrize(("side", "entry", "stop", "blocked", "unchecked"), [
    # Sàn cho lệch 3 %: 1.503,5 … 1.596,5 quanh giá 1.550.
    (LONG, "1596.5", "1500", [], []), (LONG, "1596.51", "1500", ["ENTRY_REJECTED"], []),
    (LONG, "1503.5", "1490", [], []), (LONG, "1503.49", "1490", [], ["ENTRY_FAR"]),
    (SHORT, "1503.5", "1600", [], []), (SHORT, "1503.49", "1600", ["ENTRY_REJECTED"], []),
    (SHORT, "1596.5", "1610", [], []), (SHORT, "1596.51", "1610", [], ["ENTRY_FAR"]),
    # Thừa một số 0, thiếu một số 0.
    (LONG, "15500", "15000", ["ENTRY_REJECTED", "STOP_PASSED"], []),
    (LONG, "155", "150", [], ["ENTRY_FAR"]),
    (SHORT, "155", "160", ["ENTRY_REJECTED", "STOP_PASSED"], []),
    # Giá đang chạy đã ở đúng SL hoặc bên kia SL: vào bây giờ là SL khớp ngay.
    (LONG, "1560", "1550", ["STOP_PASSED"], []), (LONG, "1560", "1549.99", [], []),
    (SHORT, "1540", "1550", ["STOP_PASSED"], []), (SHORT, "1540", "1550.01", [], []),
])
def test_entry_against_the_live_price(side, entry, stop, blocked, unchecked):  # CL-C03
    c = check(idea(side=side, entry=entry, stop=stop), facts(), now=NOW)
    assert (codes(c.blocked), codes(c.unchecked)) == (blocked, unchecked)


@pytest.mark.parametrize(("over", "code"), [
    ({"stop": "1550"}, "STOP_WRONG_SIDE"), ({"stop": "1600"}, "STOP_WRONG_SIDE"),
    ({"side": SHORT, "stop": "1500"}, "STOP_WRONG_SIDE"),
    ({"stop": "1500.005"}, "STOP_OFF_TICK"),
    ({"symbol": "BTCUSDT", "entry": "60000", "stop": "59000.05"}, "STOP_OFF_TICK"),
    ({"side": SHORT, "stop": "2600"}, "STOP_TOO_FAR"), ({"stop": "0.01"}, "PRICE_OUT_OF_RANGE"),
])
def test_bad_stop_is_named_and_gives_no_order(over, code):  # CL-C02
    c = run(**over)
    assert codes(c.blocked) == [code] and c.order is None


def test_very_near_stop_is_almost_all_costs():  # CL-C02
    c = run(stop="1549.99", entry="1550")
    assert c.costs_at_stop / c.order.loss_at_stop > D("0.99") and c.order.loss_at_stop <= 20


def test_not_enough_money_for_the_margin():
    c = run(facts(profile=settings("100", lev=1)), stop="1549")
    assert codes(c.blocked) == ["MARGIN_TOO_SMALL"] and c.blocked[0].need > 100
    # Ký quỹ lấy từ vốn **còn lại**: nhập 100, tuần này đã lỗ 9 thì chỉ còn 91.
    c = run(facts(profile=settings("100", lev=1)), stop="1525", lost_week="9")
    assert codes(c.blocked) == ["MARGIN_TOO_SMALL"] and 91 < c.blocked[0].need < 100


def test_filters_and_brackets_that_cannot_be_used_are_unknown():
    r = real_rules(symbol=ETH)
    odd = r.model_copy(update={"market_step_size": D("0.0015")})
    assert codes(run(facts(rules=odd)).unchecked) == ["FILTERS_CONFLICT"]
    # Đủ tiền nhưng lệnh lớn nhất sàn nhận còn nhỏ hơn giá trị tối thiểu.
    odd = r.model_copy(update={"max_qty": D("0.002"), "market_max_qty": D("0.002")})
    c = run(facts(rules=odd))
    assert (c.verdict, codes(c.unchecked), c.order) == (Verdict.INCOMPLETE, ["FILTERS_CONFLICT"],
                                                        None)
    # 564 USDT mà bảng ký quỹ chỉ tới 500.
    t = WEB_TABLES[ETH]
    short = t.model_copy(update={"brackets": (t.brackets[0].model_copy(update={"cap": D(500)}),)})
    assert codes(run(facts(table=short)).unchecked) == ["ORDER_TOO_LARGE"]


def test_pair_closed_or_leaving_the_exchange():
    r = real_rules(symbol=ETH)
    assert codes(run(facts(rules=r.model_copy(update={"status": "SETTLING"}))).blocked) == [
        "SYMBOL_BLOCKED"]
    gone = r.model_copy(update={"delivery_at": NOW + timedelta(days=5)})
    c = run(facts(rules=gone))
    assert codes(c.blocked) == ["DELIST"] and c.order is not None


def test_every_broken_rule_is_named_at_once():  # CL-C11
    f = facts(blocks=[EntryBlock(R.CALENDAR_HIGH, None, EconomicEvent.CPI, NOW),
                      EntryBlock(R.FUNDING_HIGH, ETH), EntryBlock(R.CALENDAR_UNKNOWN)])
    c = check(idea(entry="1600", stop="1560.001", lost_today="50", lost_week=None), f, now=NOW)
    assert codes(c.blocked) == ["ENTRY_REJECTED", "STOP_PASSED", "STOP_OFF_TICK",
                                "CALENDAR_HIGH", "FUNDING_HIGH"]
    assert codes(c.warned) == ["CAP_DAY"]
    assert codes(c.unchecked) == ["CALENDAR_UNKNOWN", "NO_LOST_WEEK"]


def test_leverage_never_exceeds_the_profile():
    assert run(facts(profile=settings(lev=5))).order.leverage == 5


def test_pair_mix_up_is_a_bug_not_a_number():
    for f in (facts(table=WEB_TABLES["BTCUSDT"], rules=None), facts(rules=real_rules())):
        with pytest.raises(ValueError, match="lệnh, bộ lọc, bậc ký quỹ không cùng một cặp"):
            check(idea(), f, now=NOW)


def test_conclusion_cannot_disagree_with_the_findings():
    ok = run()
    for bad in ({"verdict": "BLOCKED"}, {"verdict": "INCOMPLETE"}, {"order": None},
                {"blocked": (Finding(code="X"),)}, {"unchecked": (Finding(code="X"),)},
                {"blocked": (Finding(code="X"),), "verdict": "INCOMPLETE"},
                {"warned": (Finding(code="X"),)}, {"verdict": "WARNED"},
                {"warned": (Finding(code="X"),), "unchecked": (Finding(code="Y"),),
                 "verdict": "WARNED"}):
        with pytest.raises(ValidationError):
            ok.model_copy(update=bad)


@pytest.mark.parametrize("over", [
    {"entry": "0"}, {"entry": "NaN"}, {"stop": "-1"}, {"stop": None}, {"side": "BUY"},
    {"open_risk": "-0.01"}, {"lost_today": "Infinity"}, {"lost_week": "-5"},
    {"lost_week": "1000000001"}, {"quantity": "1"}])
def test_bad_input_is_rejected(over):
    body = {"symbol": ETH, "side": "LONG", "entry": "1550", "stop": "1500"}
    assert TradeToCheck.model_validate(body).open_risk is None
    with pytest.raises(ValidationError):
        TradeToCheck.model_validate(body | over)


# --- đối chiếu ------------------------------------------------------------------------------------


def random_case(rnd: random.Random):
    symbol = rnd.choice(["BTCUSDT", ETH])
    r = real_rules(symbol=symbol)
    side = rnd.choice([LONG, SHORT])
    base = 60000 if symbol == "BTCUSDT" else 1550
    entry = (D(base) * D(rnd.uniform(0.5, 2))).quantize(D("0.1"))
    gap = D(rnd.choice([rnd.uniform(0.0005, 0.02), rnd.uniform(0.01, 0.6), rnd.uniform(0.6, 0.95)]))
    stop = (entry * (1 - side.sign * gap)).quantize(D("0.1"))
    p = settings(str(rnd.choice([50, 300, 1000, 5000, 100000, 3000000])),
                 str(rnd.choice([2, 2, 1, D("0.5"), 15, 60, 100])),
                 rnd.choice([30, 30, 10, 3, 1, 50, 125]), str(rnd.choice([5, D("2.5"), 30, 100])),
                 str(rnd.choice([10, 4, 70, 100])))
    c = p.paper_capital

    def lost(top):
        x = D(rnd.uniform(0, top)).quantize(D("0.01")) if rnd.random() < 0.6 else D(0)
        return (c * x / 100).quantize(D("0.01"))
    t = TradeToCheck(symbol=symbol, side=side, entry=entry, stop=stop,
                     open_risk=lost(rnd.choice([2.2, 20])),
                     lost_today=lost(rnd.choice([5.5, 40])), lost_week=lost(rnd.choice([11, 80])))
    return t, p, r


def compare(rnd: random.Random) -> str:
    t, p, r = random_case(rnd)
    c = check(t, facts(t.symbol, profile=p, rules=r, mark=t.entry), now=NOW)
    left = check_oracle.allowed(p.paper_capital, p.risk_percent, p.daily_loss_percent,
                                p.weekly_loss_percent, t.open_risk, t.lost_today, t.lost_week)
    room = left.pop("PER_TRADE")
    assert 0 <= room - Fraction(c.room) < Fraction(1, 10**8), t
    want = check_oracle.order(t.side is LONG, t.entry, t.stop, Fraction(c.room), p.max_leverage, r,
                              WEB_TABLES[t.symbol].brackets)
    # Vượt mức nào thì phải nêu mức đó, và chỉ mức đó.
    loss = want[3] if c.order is not None else 0
    assert codes(c.warned) == [f"CAP_{k}" for k, v in left.items() if v <= 0 or loss > v], t
    if want[0] == "SMALL":
        assert c.order is None and codes(c.blocked) == ["CAP_PER_TRADE"], t
        assert Fraction(c.blocked[0].need) == want[1], t
        return "SMALL"
    if want[0] == "FAR":
        assert c.order is None and codes(c.blocked) == ["STOP_TOO_FAR"], t
        return "FAR"
    qty, lev, liq, loss = want
    if c.order is None:  # đủ mức lỗ nhưng không đủ tiền ký quỹ
        assert codes(c.blocked) == ["MARGIN_TOO_SMALL"], t
        fill = Fraction(t.entry) * (1 + t.side.sign * check_oracle.SLIP_IN)
        need = qty * fill / lev + qty * fill * check_oracle.FEE
        assert abs(Fraction(c.blocked[0].need) - need) < Fraction(1, 10**12), t
        equity = Fraction(p.paper_capital) - Fraction(max(t.lost_today, t.lost_week))
        assert need > equity, t
        return "MARGIN"
    o = c.order
    assert (Fraction(o.qty), o.leverage, Fraction(o.loss_at_stop)) == (qty, lev, loss), t
    assert (o.liquidation is None) == (liq is None), t
    assert liq is None or abs(Fraction(o.liquidation) - liq) < Fraction(1, 10**12), t
    assert loss <= room and c.verdict is (Verdict.WARNED if c.warned else Verdict.CLEAR), t
    return "WARNED" if c.warned else "ORDER"


def test_random_orders_match_a_separate_program():  # CL-C01
    rnd = random.Random(20261223)
    seen = [compare(rnd) for _ in range(3000)]
    assert {k: seen.count(k) > 20 for k in (
        "ORDER", "WARNED", "SMALL", "FAR", "MARGIN")} == dict.fromkeys(
        ("ORDER", "WARNED", "SMALL", "FAR", "MARGIN"), True)


def test_the_amount_named_is_really_enough():
    """Số USDT nêu ra để hết vướng: có đúng chừng đó thì ra được lệnh, thiếu một chút thì không."""
    need = run(facts(profile=settings("30"))).blocked[0].need * 50
    up = need.quantize(D("0.01"), ROUND_CEILING)
    assert run(facts(profile=settings(str(up)))).order is not None
    assert run(facts(profile=settings(str(up - D("0.02"))))).order is None


# --- số lấy từ tài khoản (MAN-05, CL-C60) ---------------------------------------------------------


def period(base="1000", percent=5, realized="0", worst=None, days=1) -> LossPeriod:
    base, realized = D(base), D(realized)
    worst = min(realized, D(0)) if worst is None else D(worst)
    limit, start = base * percent / 100, datetime(2026, 12, 23 if days == 1 else 21, tzinfo=UTC)
    hit = worst < 0 and worst + limit <= 0
    return LossPeriod(start=start, until=start + timedelta(days=days), base=base,
                      percent=D(percent), limit=limit,
                      realized=realized, fees=D(0), funding=D(0), worst=worst, hit=hit,
                      used=max(-realized, D(0)), left=D(0) if hit else max(limit + realized, D(0)),
                      moved=D(0))


def account(equity="1000", day=None, week=None, open_risk="0", **over) -> LossBook:
    return LossBook(**{
        "env": "MAINNET", "read_at": NOW, "history_at": NOW, "equity": D(equity),
        "capital": D(1000), "floating": D(0), "open_risk": D(open_risk), "day": day or period(),
        "week": week or period(percent=10, days=7)} | over)


BLANK = {"open_risk": None, "lost_today": None, "lost_week": None}


def with_book(b, **over) -> TradeCheck:
    t = idea(**BLANK | over)
    return check(t, facts(book=b), now=NOW)


def test_blank_boxes_are_filled_from_the_account():
    c = with_book(account())
    assert c.verdict is Verdict.CLEAR and not c.unchecked and c.account_at == NOW
    assert (c.capital, c.room, c.warned) == (1000, 20, ())
    assert c.order == run().order  # vốn và mức như khi tự khai toàn số 0


def test_account_numbers_by_hand():
    # Ví còn 950, đang mở 5, hôm nay lỗ 40 (vốn đầu ngày 990), tuần lỗ 50 (vốn đầu tuần 1.000).
    # Mỗi lệnh 19; tổng 19 − 5 = 14; ngày 49,5 − 40 − 5 = 4,5; tuần 100 − 50 − 5 = 45. Lệnh lỗ
    #   0,346 × 54,884715 = 18,99011139.
    c = with_book(account("950", period("990", realized="-40"),
                          period(percent=10, realized="-50", days=7), "5"))
    assert (c.capital, c.room, c.order.loss_at_stop) == (950, 19, D("18.99011139"))
    assert [(f.code, f.limit, f.left) for f in c.warned] == [
        ("CAP_OPEN", 19, 14), ("CAP_DAY", D("49.5"), D("4.5"))]


def test_typed_numbers_only_ever_make_it_tighter():
    b = account(day=period(realized="-10"), week=period(percent=10, realized="-10", days=7),
                open_risk="2")

    def left(**over):
        return {f.code: f.left for f in with_book(b, **over).warned}
    assert left() == {"CAP_OPEN": 18}
    assert left(open_risk="0", lost_today="0", lost_week="0") == {"CAP_OPEN": 18}
    assert left(open_risk="15") == {"CAP_OPEN": 5}
    assert left(lost_today="45") == {"CAP_OPEN": 18, "CAP_DAY": 3}  # 50 − 45 − 2
    assert left(lost_week="95") == {"CAP_OPEN": 18, "CAP_WEEK": 3}


@pytest.mark.parametrize("day,week,code,until", [
    (period(realized="-60"), None, "CAP_DAY", datetime(2026, 12, 24, tzinfo=UTC)),
    (period(realized="30", worst="-60"), None, "CAP_DAY", datetime(2026, 12, 24, tzinfo=UTC)),
    (None, period(percent=10, realized="5", worst="-100", days=7), "CAP_WEEK",
     datetime(2026, 12, 28, tzinfo=UTC))])
def test_a_limit_reached_warns_on_every_check_until_the_period_ends(day, week, code, until):
    """DEC-61: kể cả khi sau đó đã gỡ lại."""
    c = with_book(account(day=day, week=week))
    assert (c.verdict, c.blocked, c.room) == (Verdict.WARNED, (), 20)
    (f,) = c.warned
    assert (f.code, f.left, f.until, f.need) == (code, 0, until, c.order.loss_at_stop)


def test_a_limit_reached_is_named_even_without_a_profile():
    c = check(idea(**BLANK), facts(profile=None, book=account(day=period(realized="-60"))),
              now=NOW)
    assert codes(c.warned) == ["CAP_DAY"] and codes(c.unchecked) == ["NO_PROFILE"]
    assert (c.capital, c.room, c.order) == (None, None, None)
    free = check(idea(**BLANK), facts(profile=None, book=account()), now=NOW)
    assert not free.blocked + free.warned and codes(free.unchecked) == ["NO_PROFILE"]
    assert free.order is None


@pytest.mark.parametrize("over", [
    {"unexplained": D(-3)}, {"unexplained": D(3)}, {"unpriced": ("BNB",)},
    {"unknown_kinds": ("X",)}])
def test_an_incomplete_ledger_is_never_clear(over):
    c = with_book(account(**over))
    assert c.verdict is Verdict.INCOMPLETE and codes(c.unchecked) == ["LEDGER_INCOMPLETE"]


def test_open_risk_that_cannot_be_counted_is_not_clear():
    c = with_book(account(open_risk="3", open_risk_partial=True))
    assert codes(c.unchecked) == ["NO_OPEN_RISK"] and c.warned[0].left == 17
    assert not with_book(account(open_risk_partial=True), open_risk="4").unchecked


def test_empty_wallet_has_no_order():
    c = with_book(account("0", period("0"), period("0", 10, days=7)))
    assert c.order is None and c.verdict is not Verdict.CLEAR
    assert with_book(account("-5", period("0"), period("0", 10, days=7))).order is None

