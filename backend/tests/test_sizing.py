"""GĐ5 bước 1 — RSK-01..03 (case 5-C01 … 5-C12): giá thanh lý, chi phí, khối lượng, đòn bẩy.

Số chuẩn: hai ví dụ trên trang hướng dẫn của Binance, và các phép tính tay ghi ngay trong test.
"""

from __future__ import annotations

import random
from datetime import date
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from crypto_trading.common.enums import Side
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.margin import MarginBracket, MarginTable
from crypto_trading.risk.liquidation import OutOfTable, liquidation_price, root
from crypto_trading.risk.sizing import (
    Costs,
    Refusal,
    Refused,
    SizedOrder,
    size_order,
    stop_on_tick,
)
from tests.test_market_facts import rules as real_rules

LONG, SHORT = Side.LONG, Side.SHORT
BTC, ETH = WEB_TABLES["BTCUSDT"], WEB_TABLES["ETHUSDT"]
FREE = Costs(taker_fee=D(0), entry_slippage=D(0), stop_slippage=D(0), funding=D(0))
COSTS = Costs(taker_fee=D("0.0005"), entry_slippage=D("0.0002"), stop_slippage=D("0.001"),
              funding=D("0.0003"))


def rules(symbol="BTCUSDT", **over):
    return real_rules(symbol=symbol).model_copy(update=over)


def order(side=LONG, entry="40000", stop="39600", budget="20", available="1000", lev=30,
          costs=FREE, r=None, table=BTC):
    return size_order(side=side, entry=D(entry), stop=D(stop), risk_budget=D(budget),
                      available=D(available), max_leverage=lev, costs=costs, rules=r or rules(),
                      table=table)


# --- giá thanh lý ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("qty", "entry", "equity", "mmr", "cum", "expected"), [
    # Trang hướng dẫn Binance (b3c689c1…), ví dụ hai vị thế mua. ``equity`` = WB − TMM + UPNL.
    ("3683.979", "1456.84", D("1535443.01") - D("71200.81144") - D("56354.57"), "0.1", "135365",
     "1153.26"),
    ("109.488", "32481.98", D("1535443.01") - D("356512.508") - D("448192.89"), "0.025", "16300",
     "26316.89"),
])
def test_official_binance_examples(qty, entry, equity, mmr, cum, expected):
    got = root(LONG, D(qty), D(entry), equity, D(mmr), D(cum))
    assert got.quantize(D("0.01")) == D(expected)


def test_isolated_by_hand():
    # 0,01 BTC ở 45.000, x30: ký quỹ 15.
    # Mua: (450 − 15) / (0,01 × 0,996). Bán: 465 / (0,01 × 1,004).
    q, e, m = D("0.01"), D(45000), D(15)
    assert liquidation_price(LONG, q, e, m, BTC).quantize(D("0.01")) == D("43674.70")
    assert liquidation_price(SHORT, q, e, m, BTC).quantize(D("0.01")) == D("46314.74")


def test_position_can_change_bracket_on_the_way_to_liquidation():
    # Mua 305.000 USDT (bậc 2), x20. Lúc thanh lý còn 290.914 → bậc 1: 289.750 / 9,96.
    p = liquidation_price(LONG, D(10), D(30500), D(15250), BTC)
    assert p.quantize(D("0.01")) == D("29091.37")
    # Bán 295.000 USDT (bậc 1), x20. Lúc thanh lý 308.507 USDT → bậc 2: (309.750 + 300) / 10,05.
    p = liquidation_price(SHORT, D(10), D(29500), D(14750), BTC)
    assert p.quantize(D("0.01")) == D("30850.75")


def test_long_without_leverage_cannot_be_liquidated():
    assert liquidation_price(LONG, D(1), D(40000), D(40000), BTC) is None
    assert liquidation_price(LONG, D(1), D(40000), D(39999), BTC) > 0
    assert liquidation_price(SHORT, D(1), D(40000), D(40000), BTC) > 40000


def test_liquidation_outside_the_table_is_refused_not_guessed():
    with pytest.raises(OutOfTable):
        liquidation_price(LONG, D(50000), D(40000), D(10**9), BTC)
    with pytest.raises(OutOfTable):  # lúc vào còn trong bảng, lúc thanh lý thì không
        liquidation_price(SHORT, D(40000), D(40000), D(1_600_000_000), BTC)


@pytest.mark.parametrize("bad", [("0", "1", "1"), ("1", "0", "1"), ("1", "1", "0"),
                                 ("1", "1", "-1")])
def test_liquidation_needs_positive_input(bad):
    with pytest.raises(ValueError, match="dương"):
        liquidation_price(LONG, *(D(x) for x in bad), BTC)


def maintenance(notional: float, table: MarginTable) -> float:
    """Tra bậc từng dòng, không dùng code đang kiểm."""
    for b in table.brackets:
        if notional < float(b.cap):
            return notional * float(b.mmr) - float(b.cum)
    raise AssertionError


def test_liquidation_agrees_with_walking_the_price():
    """Chia đôi để tìm giá mà ký quỹ + lãi lỗ vừa bằng ký quỹ duy trì, vị thế từ nhỏ tới lớn."""
    rng, brackets = random.Random(5), set()
    for _ in range(400):
        table, side, e = rng.choice([BTC, ETH]), rng.choice([LONG, SHORT]), rng.uniform(900, 90000)
        n = 10 ** rng.uniform(2, 8)
        start = table.at(D(n))
        m = n / rng.randint(1, start.max_leverage)
        q = n / e
        near, far = e, (0.0 if side is LONG else 3 * e)
        for _ in range(200):
            mid = (near + far) / 2
            alive = m + side.sign * q * (mid - e) > maintenance(q * mid, table)
            near, far = (mid, far) if alive else (near, mid)
        got = liquidation_price(side, D(q), D(e), D(m), table)
        assert float(got or 0) == pytest.approx(near, rel=1e-9, abs=1e-6)
        if got:
            brackets.add((side, table.at(D(n)).mmr != table.at(D(q) * got).mmr))
    assert len(brackets) == 4  # cả hai chiều, có và không đổi bậc


# --- bảng bậc ký quỹ ------------------------------------------------------------------------------


def test_web_tables_are_what_the_page_showed():
    assert [t.symbol for t in WEB_TABLES.values()] == list(WEB_TABLES)
    assert {(t.source, t.read_on) for t in WEB_TABLES.values()} == {
        ("BINANCE_WEB", date(2026, 12, 23))}
    assert BTC.brackets[0] == MarginBracket(floor=0, cap=300_000, max_leverage=150,
                                            mmr=D("0.004"), cum=0)
    assert BTC.brackets[4].cap == 70_000_000 and ETH.brackets[4].cap == 50_000_000
    assert (BTC.top, ETH.top) == (1_800_000_000, 1_200_000_000)
    assert len(BTC.brackets) == len(ETH.brackets) == 12


@pytest.mark.parametrize(("notional", "lev"), [
    ("0", 150), ("299999.99", 150), ("300000", 100), ("1799999999", 1), ("1800000000", None)])
def test_bracket_lookup_at_the_edges(notional, lev):
    b = BTC.at(D(notional))
    assert (b and b.max_leverage) == lev


@pytest.mark.parametrize(("i", "change"), [
    (0, {"floor": 1}), (0, {"cum": 1}), (1, {"floor": 300_001}), (1, {"cum": 301}),
    (1, {"mmr": D("0.004")}), (1, {"mmr": D("0.0051")}), (1, {"max_leverage": 150}),
    (11, {"cap": 1_200_000_000}),
])
def test_table_with_a_wrong_number_is_rejected(i, change):
    rows = [b.model_dump() for b in BTC.brackets]
    rows[i] |= change
    with pytest.raises(ValidationError):
        MarginTable(symbol="BTCUSDT", source="BINANCE_WEB", read_on=date(2026, 12, 23),
                    brackets=rows)


@pytest.mark.parametrize("rows", [
    [(0, 100, 10, "0.01", 1)],  # bậc đầu có cum
    [(0, 100, 10, "0.01", 0), (200, 300, 5, "0.02", 2)],  # hở 100–200, cum vẫn liền mạch
    [(0, 100, 10, "0.01", 0), (100, 200, 5, "0.01", 0)],  # mmr không tăng
])
def test_each_rule_of_the_table_holds_on_its_own(rows):
    with pytest.raises(ValidationError):
        MarginTable(symbol="BTCUSDT", source="BINANCE_API", read_on=date(2026, 12, 23), brackets=[
            {"floor": f, "cap": c, "max_leverage": x, "mmr": D(m), "cum": k}
            for f, c, x, m, k in rows])


def test_empty_table_is_rejected():
    with pytest.raises(ValidationError):
        MarginTable(symbol="BTCUSDT", source="BINANCE_WEB", read_on=date(2026, 12, 23), brackets=())


# --- chi phí --------------------------------------------------------------------------------------


def test_loss_per_unit_by_hand():
    # Mua 40.000, SL 39.600. Khớp vào 40.008; SL khớp 39.560,4.
    # Giá 447,6 + phí 0,0005 × 79.568,4 = 39,7842 + funding 0,0003 × 40.008 = 12,0024.
    assert COSTS.loss_per_unit(LONG, D(40000), D(39600)) == D("499.3866")
    # Bán 40.000, SL 40.400. Khớp vào 39.992; SL khớp 40.440,4.
    # Giá 448,4 + phí 0,0005 × 80.432,4 = 40,2162 + funding 0,0003 × 40.440,4 = 12,13212.
    assert COSTS.loss_per_unit(SHORT, D(40000), D(40400)) == D("500.74832")
    assert FREE.loss_per_unit(LONG, D(40000), D(39600)) == 400


def test_costs_have_no_default_and_refuse_nonsense():
    for name in Costs.model_fields:
        with pytest.raises(ValidationError):
            Costs(**{k: v for k, v in COSTS.model_dump().items() if k != name})
        for bad in ("-0.0001", "0.05", "NaN"):
            with pytest.raises(ValidationError):
                COSTS.model_copy(update={name: D(bad)})


# --- khối lượng và đòn bẩy ------------------------------------------------------------------------


def test_sizing_by_hand():
    # Được lỗ 20, SL 400 → 0,05 BTC = 2.000 USDT, x30 ký quỹ 66,67.
    # Thanh lý (2.000 − 66,67) / (0,05 × 0,996).
    o = order()
    assert isinstance(o, SizedOrder)
    assert (o.symbol, o.side, o.qty, o.leverage) == ("BTCUSDT", LONG, D("0.05"), 30)
    assert (o.notional, o.loss_at_stop) == (2000, 20)
    assert o.margin.quantize(D("0.01")) == D("66.67")
    assert o.liquidation.quantize(D("0.01")) == D("38821.95")


def test_sizing_with_costs_by_hand():
    # 20 / 499,3866 = 0,04004… → 0,040 BTC; lỗ 19,975464. Giá trị 0,04 × 40.008 = 1.600,32.
    o = order(costs=COSTS)
    assert (o.qty, o.loss_at_stop, o.notional) == (D("0.04"), D("19.975464"), D("1600.32"))
    # Ký quỹ 53,344, trừ funding dự phòng 0,480096 → (1.600,32 − 52,863904) / (0,04 × 0,996).
    assert o.margin == D("53.344")
    assert o.liquidation.quantize(D("0.01")) == D("38841.77")


def test_quantity_is_always_rounded_down():
    assert order(budget="20.39").qty == D("0.050")
    assert order(budget="20.4").qty == D("0.051")


@pytest.mark.parametrize("side", [LONG, SHORT])
def test_leverage_is_lowered_until_the_buffer_holds(side):
    """SL cách 4 % → giá thanh lý phải cách ≥ 6 %. Tính tay: mua x15 → 6,29 %, x16 → 5,87 %;
    bán x15 → 6,24 %, x16 → 5,83 %."""
    o = order(side, stop="38400" if side is LONG else "41600", budget="80")
    assert (o.leverage, o.qty, o.loss_at_stop) == (15, D("0.05"), 80)
    assert abs(o.liquidation - 40000) >= D("1.5") * 1600


def test_buffer_edge_is_inclusive():
    """Đặt SL đúng 1/1,5 khoảng tới giá thanh lý của x30 thì còn x30; xa thêm một bước thì x29."""
    r = rules(tick_size=D("0.0000001"), step_size=D("0.0000001"), market_step_size=D("0.0000001"))
    far = (D(40000) - liquidation_price(LONG, D(1), D(40000), D(40000) / 30, BTC)) / D("1.5")
    edge = (40000 - far).quantize(D("0.0000001"), rounding="ROUND_UP")
    assert order(stop=str(edge), r=r).leverage == 30
    assert order(stop=str(edge - D("0.001")), r=r).leverage == 29


def test_buffer_exactly_met_is_enough():
    # Bán 40.160, x25: thanh lý 40.160 × 1,04 / 1,004 = 41.600, cách 1.440 = 1,5 × 960.
    o = order(SHORT, entry="40160", stop="41120", budget="48")
    assert (o.leverage, o.liquidation) == (25, 41600)


def test_user_leverage_is_a_ceiling_and_changes_only_margin():
    a, b = order(lev=30), order(lev=5)
    assert (a.leverage, b.leverage) == (30, 5)
    assert (a.qty, a.loss_at_stop) == (b.qty, b.loss_at_stop)
    assert order(lev=1, available="3000").liquidation is None


def test_exchange_leverage_limit_of_the_bracket_applies():
    # 4 triệu USDT: bậc 4, tối đa x50.
    o = order(lev=150, budget="4000", available="100000", stop="39960")
    assert (o.notional, o.leverage) == (4_000_000, 50)


def test_funding_reserve_larger_than_margin_lowers_leverage():
    o = order(costs=FREE.model_copy(update={"funding": D("0.04")}))
    assert o.leverage < 25 and o.liquidation < o.stop


def test_short_with_a_very_far_stop_is_refused():
    # Bán, x1: giá thanh lý cách 99,2 % → SL xa nhất 66 %.
    assert order(SHORT, stop="66400", budget="500", available="9999").leverage == 1
    assert order(SHORT, stop="66500", budget="500", available="9999") == Refused(
        reason=Refusal.STOP_TOO_FAR)


def test_small_capital_is_refused_with_the_amount_needed():
    # Lệnh nhỏ nhất: 50 USDT / 40.000 = 0,00125 → 0,002 BTC; SL 400 → phải được phép lỗ 0,8 USDT.
    assert order(budget="0.79") == Refused(reason=Refusal.BUDGET_TOO_SMALL, need=D("0.8"))
    assert order(budget="0.8").qty == D("0.002")
    for zero in ("0", "-5"):
        assert order(budget=zero).reason is Refusal.BUDGET_TOO_SMALL


def test_minimum_value_leaves_room_for_a_lower_price():
    """Đúng 50 USDT ở giá đang xét có thể thành 49,99 lúc sàn nhận → phải lên một bước."""
    kw = {"entry": "50000", "stop": "49500", "budget": "0.6"}
    assert order(**kw).qty == D("0.001")
    slip = FREE.model_copy(update={"entry_slippage": D("0.0002")})
    assert order(**kw, costs=slip).reason is Refusal.BUDGET_TOO_SMALL


def test_margin_must_also_cover_the_entry_fee():
    o = order(costs=COSTS)
    need = o.margin + D("0.0005") * o.notional
    assert order(costs=COSTS, available=str(need)) == o
    assert order(costs=COSTS, available=str(need - D("0.000001"))) == Refused(
        reason=Refusal.MARGIN_TOO_SMALL, need=need)


@pytest.mark.parametrize(("kw", "reason"), [
    ({"stop": "40000"}, Refusal.STOP_WRONG_SIDE), ({"stop": "40400"}, Refusal.STOP_WRONG_SIDE),
    ({"side": SHORT}, Refusal.STOP_WRONG_SIDE), ({"stop": "39600.05"}, Refusal.STOP_OFF_TICK),
    ({"stop": "500"}, Refusal.PRICE_OUT_OF_RANGE), ({"entry": "4529764.1"},
                                                    Refusal.PRICE_OUT_OF_RANGE),
    ({"r": rules(status="SETTLING")}, Refusal.SYMBOL_BLOCKED),
    ({"r": rules(step_size=D("0.0007"))}, Refusal.FILTERS_CONFLICT),
    ({"budget": "99999999", "r": rules(max_qty=99999, market_max_qty=99999)},
     Refusal.ORDER_TOO_LARGE),
])
def test_refused(kw, reason):
    assert order(**kw) == Refused(reason=reason)


def test_short_that_leaves_the_table_before_liquidation_is_refused():
    r = rules(max_qty=99999, market_max_qty=40000)
    assert order(SHORT, stop="40400", budget="99999999", available="9999999999", r=r) == Refused(
        reason=Refusal.ORDER_TOO_LARGE)


@pytest.mark.parametrize(("over", "qty"), [
    ({"market_max_qty": D("0.03")}, "0.03"), ({"max_qty": D("0.02")}, "0.02"),
    ({"step_size": D("0.02")}, "0.04"), ({"market_step_size": D("0.02")}, "0.04"),
])
def test_both_quantity_filters_apply(over, qty):
    assert order(r=rules(**over)).qty == D(qty)


@pytest.mark.parametrize("name", ["min_qty", "market_min_qty"])
def test_both_minimum_quantities_apply(name):
    assert order(r=rules(**{name: D("0.06")})) == Refused(
        reason=Refusal.BUDGET_TOO_SMALL, need=D(24))


@pytest.mark.parametrize(("side", "stop", "tick", "expected"), [
    (LONG, "39600.01", "0.10", "39600.1"), (SHORT, "40400.09", "0.10", "40400"),
    (LONG, "39600.1", "0.10", "39600.1"), (SHORT, "1500.017", "0.01", "1500.01")])
def test_stop_moves_to_the_tick_nearer_the_entry(side, stop, tick, expected):
    assert stop_on_tick(side, D(stop), D(tick)) == D(expected)


def test_wrong_calls_raise():
    with pytest.raises(ValueError, match="cùng một cặp"):
        order(table=ETH)
    with pytest.raises(ValueError, match="đòn bẩy"):
        order(lev=0)
    args = {"side": LONG, "entry": D(40000), "stop": D(39600), "risk_budget": D(20),
            "available": D(1000), "max_leverage": 30, "costs": FREE, "rules": rules(),
            "table": BTC}
    assert isinstance(size_order(**args), SizedOrder)
    for name in ("entry", "stop", "risk_budget", "available"):
        with pytest.raises(TypeError, match="Decimal"):
            size_order(**args | {name: float(args[name])})


def test_random_orders_never_break_a_rule():
    """Kiểm lại từng luật bằng số thực, viết riêng, trên 1.500 tình huống ngẫu nhiên."""
    rng, seen = random.Random(11), {}
    for _ in range(1500):
        sym = rng.choice(["BTCUSDT", "ETHUSDT"])
        r, table, side = rules(sym), WEB_TABLES[sym], rng.choice([LONG, SHORT])
        e = round(rng.uniform(20000, 90000) if sym == "BTCUSDT" else rng.uniform(900, 6000), 2)
        s = round(e * (1 - side.sign * 10 ** rng.uniform(-3, -0.3)), 1)
        c = Costs(**{k: D(str(round(rng.uniform(0, 0.002), 6))) for k in Costs.model_fields})
        budget, free, lev = round(10 ** rng.uniform(-1, 4), 2), 10 ** rng.uniform(1, 5), \
            rng.randint(1, 60)
        o = order(side, str(e), str(s), str(budget), str(round(free, 2)), lev, c, r, table)
        if isinstance(o, Refused):
            seen[o.reason] = seen.get(o.reason, 0) + 1
            continue
        seen["ok"] = seen.get("ok", 0) + 1
        k, q = side.sign, float(o.qty)
        fill, out = e * (1 + k * float(c.entry_slippage)), s * (1 - k * float(c.stop_slippage))
        loss = q * (k * (fill - out) + float(c.taker_fee) * (fill + out)
                    + float(c.funding) * max(fill, out))
        assert loss == pytest.approx(float(o.loss_at_stop)) and loss <= budget * (1 + 1e-12)
        # Không bỏ phí ngân sách: thêm một bước nữa là vượt.
        assert (q + 0.001) * loss / q > budget or o.qty == r.market_max_qty
        assert o.qty % r.market_step_size == 0 and o.qty * o.entry >= r.min_notional

        def keeps_buffer(x, fill=fill, q=q, k=k, s=s, c=c, table=table):
            left = q * fill * (1 / x - float(c.funding))
            p = fill - 1.5 * (fill - s)  # giá ở đúng khoảng đệm: phải còn sống
            return p <= 0 or left > 0 and left + k * q * (p - fill) >= maintenance(q * p, table)
        top = min(lev, table.at(D(q * fill)).max_leverage)
        assert o.leverage == next(x for x in range(top, 0, -1) if keeps_buffer(x))
        assert q * fill * (1 / o.leverage + float(c.taker_fee)) <= free
    assert {"ok", Refusal.BUDGET_TOO_SMALL, Refusal.MARGIN_TOO_SMALL} <= set(seen)
    assert seen["ok"] > 500

