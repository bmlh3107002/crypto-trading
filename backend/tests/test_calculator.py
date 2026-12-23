"""RPF-03 (case 5-C28 … 5-C31): tính thử một lệnh tự nhập. Số chuẩn là phép tính tay ghi trong test.

Công thức giá thanh lý đã đối chiếu với ví dụ của Binance ở ``test_sizing.py``.
"""

from __future__ import annotations

import random
from contextlib import contextmanager
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from crypto_trading.api.app import create_app
from crypto_trading.common.enums import BinanceEnv, Side
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.risk import policy
from crypto_trading.risk.calculator import (
    CalcRefusal,
    CalcRefused,
    CalcWarning,
    TradeIdea,
    TradeMath,
    breakeven,
    calculate,
)
from crypto_trading.risk.liquidation import liquidation_price
from crypto_trading.risk.sizing import Costs
from crypto_trading.storage.market_facts import RulesStore
from tests.conftest import T0
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_market_facts import rules as real_rules

LONG, SHORT = Side.LONG, Side.SHORT
W = CalcWarning
FREE = Costs(taker_fee=D(0), entry_slippage=D(0), stop_slippage=D(0), funding=D(0))


def idea(**over) -> TradeIdea:
    base = {"symbol": "BTCUSDT", "side": LONG, "entry": D(40000), "leverage": 20}
    if "risk_percent" not in over:
        base["margin"] = D(100)
    return TradeIdea(**base | {k: D(v) if isinstance(v, str) and k not in ("symbol", "side") else v
                               for k, v in over.items()})


def calc(costs=policy.COSTS, rules=None, **over):
    i = idea(**over)
    return calculate(i, costs=costs, rules=rules or real_rules(symbol=i.symbol),
                     table=WEB_TABLES[i.symbol])


# --- số tính tay ----------------------------------------------------------------------------------


def test_long_by_hand():
    # Ký quỹ 100 × 20 = 2.000 USDT → 0,05 BTC. Phí vào 0,05 % = 1.
    # Thanh lý: (2.000 − 100) / (0,05 × 0,996) = 38.152,61 → lên 38.152,7. Trả hết funding 2 USDT:
    #   (2.000 − 98) / 0,0498 = 38.192,77 → 38.192,8.
    # Hòa vốn: 40.000 × 1,0005 / 0,9995 = 40.040,02 → 40.040,1. Thêm funding: 40.020 / 0,9985 =
    #   40.080,12 → 40.080,2.
    # SL 39.000, khớp 38.961: 1.039 + 0,0005 × 78.961 + 0,001 × 40.000 = 1.118,4805 × 0,05.
    # TP 42.000, khớp 41.958: 1.958 − 0,0005 × 81.958 − 0,001 × 41.958 = 1.875,063 × 0,05.
    r = calc(stop="39000", target="42000", capital="1000")
    assert (r.qty, r.notional, r.margin, r.entry_fee) == (D("0.05"), 2000, 100, 1)
    assert (r.liquidation, r.liquidation_after_funding) == (D("38152.7"), D("38192.8"))
    assert r.liquidation_distance == D("0.0461825")  # 1.847,3 / 40.000
    assert (r.breakeven, r.breakeven_after_funding) == (D("40040.1"), D("40080.2"))
    assert (r.loss_at_stop, r.profit_at_target) == (D("55.924025"), D("93.75315"))
    assert r.reward_ratio.quantize(D("0.0001")) == D("1.6764")
    assert (r.loss_if_liquidated, r.loss_percent) == (101, D("5.5924025"))
    assert r.warnings == (W.OVER_RISK,)


def test_short_by_risk_by_hand():
    # Vốn 1.000, chịu lỗ 2 % = 20. SL 40.400 khớp 40.440,4: 440,4 + 0,0005 × 80.440,4 +
    #   0,001 × 40.440,4 = 521,0606 mỗi BTC → 0,038 BTC (làm tròn xuống), lỗ 19,8003028.
    # Thanh lý: (1.520 + 76) / (0,038 × 1,004) = 41.832,67 → xuống 41.832,6.
    # Hòa vốn: 39.980 / 1,0005 = 39.960,02 → 39.960,0. Funding: 39.940 / 1,0005 = 39.920,04.
    r = calc(side=SHORT, stop="40400", capital="1000", risk_percent="2")
    assert (r.qty, r.margin, r.loss_at_stop) == (D("0.038"), 76, D("19.8003028"))
    assert r.liquidation == D("41832.6")
    assert (r.breakeven, r.breakeven_after_funding) == (D("39960.0"), D("39920.0"))
    assert (r.profit_at_target, r.reward_ratio, r.warnings) == (None, None, ())


def test_no_stop_shows_what_can_be_lost():
    r = calc(capital="1000")
    assert (r.loss_at_stop, r.loss_if_liquidated, r.loss_percent) == (None, 101, D("10.1"))
    assert r.warnings == (W.NO_STOP, W.OVER_RISK) and r.safe_leverage is None
    assert calc().loss_percent is None and calc().warnings == (W.NO_STOP,)


def test_x1_long_cannot_be_liquidated():
    r = calc(leverage=1, margin="1000", stop="20000")
    assert (r.liquidation, r.liquidation_distance) == (None, None)
    assert r.loss_at_stop is not None and r.warnings == ()


def test_target_inside_the_fees_is_shown_as_a_loss():
    r = calc(target="40030")
    assert r.profit_at_target < 0 and r.reward_ratio is None


def test_quantity_does_not_lose_a_step_to_division():
    # 1.000 × 3 / 50.000 = 0,06 đúng; chia trước thì ra 0,0599999… → 0,059.
    assert calc(entry="50000", leverage=3, margin="1000").qty == D("0.06")


def test_eth_uses_its_own_tick_and_step():
    r = calc(symbol="ETHUSDT", entry="1546.23", margin="50", leverage=10)
    assert r.qty == D("0.323")  # 500 / 1.546,23 = 0,32336
    assert r.liquidation.normalize() == r.liquidation.quantize(D("0.01")).normalize()


# --- tính chất ------------------------------------------------------------------------------------


@pytest.mark.parametrize("side", [LONG, SHORT])
@pytest.mark.parametrize("funding", ["0", "0.001"])
def test_breakeven_is_where_the_loss_is_zero(side, funding):
    c = Costs(taker_fee=D("0.0005"), entry_slippage=D(0), stop_slippage=D(0), funding=D(funding))
    p = breakeven(side, D(40000), c.taker_fee, c.funding)
    assert abs(c.loss_per_unit(side, D(40000), p)) < D("1e-15")
    assert side.sign * (p - 40000) > 0


def test_random_orders_hold_every_promise():
    rnd, seen = random.Random(7), set()
    for _ in range(600):
        side, entry = rnd.choice([LONG, SHORT]), D(rnd.randint(200000, 900000)) / 10
        gap = D(rnd.randint(5, 1500)) / 10000
        lev, by_risk = rnd.randint(1, 60), rnd.random() < 0.5
        r = calc(side=side, entry=entry, leverage=lev, capital=D(5000),
                 stop=(entry * (1 - side.sign * gap)).quantize(D("0.1")),
                 **({"risk_percent": D(3)} if by_risk else {"margin": D(rnd.randint(50, 6000))}))
        if isinstance(r, CalcRefused):
            seen.add(r.reason)
            continue
        s, w, stop_gap = side.sign, set(r.warnings), entry * gap
        seen |= w
        assert r.qty % D("0.001") == 0 and r.margin * lev == pytest.approx(r.notional)
        if r.liquidation is not None:
            # Bằng công thức gốc, chỉ được lệch dưới một bước giá, về phía giá vào.
            raw = liquidation_price(side, r.qty, entry, r.notional / lev, WEB_TABLES["BTCUSDT"])
            assert 0 <= s * (r.liquidation - raw) < D("0.1")
            assert s * (r.liquidation_after_funding - r.liquidation) >= 0
        if by_risk and r.loss_at_stop is not None:
            assert r.loss_at_stop <= 150
        assert (r.loss_at_stop is None) == (W.LIQUIDATED_FIRST in w)
        near = {W.LIQUIDATED_FIRST, W.LIQUIDATION_NEAR} & w
        if lev <= 30:
            assert bool(near) == (r.safe_leverage is None or lev > r.safe_leverage), (r, stop_gap)
        assert (W.OVER_LEVERAGE in w) == (lev > 30)
        assert (W.OVER_CAPITAL in w) == (r.margin + r.entry_fee > 5000)
        assert (W.OVER_RISK in w) == (r.loss_percent > 2)
    assert set(W) - {W.NO_STOP} <= seen


# --- cảnh báo ở ranh giới ------------------------------------------------------------------------


def test_stop_beyond_or_at_liquidation():  # 5-C29
    # Thanh lý ở 38.152,7: SL đúng giá đó hoặc xa hơn thì không bao giờ khớp.
    for stop, first in (("38152.8", False), ("38152.7", True), ("38000", True)):
        r = calc(stop=stop)
        assert (W.LIQUIDATED_FIRST in r.warnings) is first
        assert (r.loss_at_stop is None) is first and r.reward_ratio is None
        assert (W.LIQUIDATION_NEAR in r.warnings) is not first  # không báo hai lần
    assert calc(stop="38000", target="42000").profit_at_target > 0


def test_buffer_edge():
    # Không phí: thanh lý 38.152,7 cách 1.847,3 → đủ 1,5 lần nếu SL cách ≤ 1.231,53.
    assert W.LIQUIDATION_NEAR not in calc(costs=FREE, stop="38768.5").warnings
    assert W.LIQUIDATION_NEAR in calc(costs=FREE, stop="38768.4").warnings


def test_buffer_counts_the_funding_reserve_like_the_bot():
    # Trả hết funding: thanh lý 38.192,8, cách 1.807,2 → SL cách ≤ 1.204,8.
    assert W.LIQUIDATION_NEAR not in calc(stop="38795.2").warnings
    assert W.LIQUIDATION_NEAR in calc(stop="38795.1").warnings


def test_safe_leverage_is_the_highest_that_passes():
    r = calc(stop="38000", leverage=20)
    assert r.safe_leverage == 12
    assert not {W.LIQUIDATED_FIRST, W.LIQUIDATION_NEAR} & set(calc(stop="38000",
                                                                   leverage=12).warnings)
    assert W.LIQUIDATION_NEAR in calc(stop="38000", leverage=13).warnings
    # SL sát: trần vẫn là x30 của bot, dù sàn cho hơn.
    assert calc(stop="39900", leverage=100).safe_leverage == policy.MAX_LEVERAGE
    # Bán, SL gấp đôi giá: x1 cũng không đủ xa.
    assert calc(side=SHORT, stop="80000", leverage=1).safe_leverage is None


def test_limits_of_the_bot_only_warn():  # 5-C28
    assert W.OVER_LEVERAGE not in calc(leverage=30).warnings
    assert W.OVER_LEVERAGE in calc(leverage=31).warnings
    r = calc(risk_percent="50", capital="1000", stop="39600", leverage=100)
    assert isinstance(r, TradeMath) and {W.OVER_RISK, W.OVER_LEVERAGE} <= set(r.warnings)
    # Ký quỹ 100 + phí 1 = 101.
    assert W.OVER_CAPITAL not in calc(capital="101").warnings
    assert W.OVER_CAPITAL in calc(capital="100.99").warnings
    # Lỗ đúng 2 % vốn chưa phải là quá: 55,924025 / 2 %.
    assert W.OVER_RISK not in calc(stop="39000", capital="2796.20125").warnings
    assert W.OVER_RISK in calc(stop="39000", capital="2796.20").warnings


# --- từ chối --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("over", "reason", "need"), [
    ({"stop": "40000"}, "STOP_WRONG_SIDE", None), ({"stop": "41000"}, "STOP_WRONG_SIDE", None),
    ({"side": SHORT, "stop": "39000"}, "STOP_WRONG_SIDE", None),
    ({"target": "40000"}, "TARGET_WRONG_SIDE", None),
    ({"side": SHORT, "target": "41000"}, "TARGET_WRONG_SIDE", None),
    ({"entry": "0.01"}, "PRICE_OUT_OF_RANGE", None),
    ({"target": "99999999"}, "PRICE_OUT_OF_RANGE", None),
    ({"stop": "0.01"}, "PRICE_OUT_OF_RANGE", None),
    ({"leverage": 151}, "LEVERAGE_TOO_HIGH", D(150)),
    # 5.000 × 100 = 500.000 USDT: bậc 2, tối đa x100; 101 thì quá.
    ({"margin": "5000", "leverage": 101}, "LEVERAGE_TOO_HIGH", D(100)),
    ({"margin": "900000000", "leverage": 1}, "ORDER_TOO_LARGE", None),
    ({"margin": "99999999", "leverage": 20}, "ORDER_TOO_LARGE", None),
])
def test_refused(over, reason, need):  # 5-C30
    r = calc(**over)
    assert isinstance(r, CalcRefused) and (r.reason, r.need) == (CalcRefusal(reason), need)


def test_too_small_names_an_amount_that_really_works():  # 5-C30
    for over, key in (({"margin": "1"}, "margin"),
                      ({"risk_percent": "2", "capital": "5", "stop": "39600"}, "capital")):
        r = calc(**over)
        assert r.reason is CalcRefusal.ORDER_TOO_SMALL
        up = r.need.quantize(D("0.01"), rounding="ROUND_CEILING")
        assert isinstance(calc(**over | {key: up}), TradeMath)
        assert isinstance(calc(**over | {key: up - D("0.02")}), CalcRefused)


def test_smallest_order_by_hand():
    # Sàn đòi ít nhất 50 USDT: 50 / 40.000 = 0,00125 → 0,002 BTC. Ký quỹ x20 = 4. Theo rủi ro 2 %,
    # SL 39.600 khớp 39.560,4: 439,6 + 0,0005 × 79.560,4 + 40 = 519,3802 × 0,002 / 2 %.
    assert calc(margin="3.99").need == 4
    assert calc(risk_percent="2", capital="5", stop="39600").need == D("51.93802")


def test_highest_leverage_of_the_bracket_is_allowed():
    assert calc(leverage=150).margin == pytest.approx(D(100))
    assert calc(margin="5000", leverage=100).notional == 500_000
    # 20 triệu USDT: bậc x25, thấp hơn trần x30 của bot.
    assert calc(entry="500000", margin="1000000", stop="499000").safe_leverage == 25


def test_liquidation_outside_the_table_is_refused():
    big = real_rules().model_copy(update={"max_qty": D(100000), "market_max_qty": D(100000)})
    r = calc(rules=big, side=SHORT, leverage=1, stop="40100", capital="1000000000",
             risk_percent="0.9")
    assert r.reason == "ORDER_TOO_LARGE"


def test_rules_of_the_exchange_are_respected():
    r = real_rules()
    assert calc(rules=r.model_copy(update={"status": "SETTLING"})).reason == "SYMBOL_BLOCKED"
    odd = r.model_copy(update={"market_step_size": D("0.0015")})
    assert calc(rules=odd).reason == "FILTERS_CONFLICT"
    assert calc(rules=r.model_copy(update={"market_step_size": D("0.02")})).qty == D("0.04")
    assert calc(rules=r.model_copy(update={"market_max_qty": D("0.049")})).reason == \
        "ORDER_TOO_LARGE"
    assert calc(rules=r.model_copy(update={"max_qty": D("0.049")})).reason == "ORDER_TOO_LARGE"
    assert isinstance(calc(rules=r.model_copy(update={"max_qty": D("0.05")})), TradeMath)
    for k in ("min_qty", "market_min_qty"):
        assert calc(rules=r.model_copy(update={k: D("0.051")})).reason == "ORDER_TOO_SMALL"


def test_pair_mix_up_is_a_bug_not_a_number():
    with pytest.raises(ValueError, match="không cùng một cặp"):
        calculate(idea(), costs=policy.COSTS, rules=real_rules(symbol="ETHUSDT"),
                  table=WEB_TABLES["BTCUSDT"])
    with pytest.raises(ValueError, match="không cùng một cặp"):
        calculate(idea(), costs=policy.COSTS, rules=real_rules(), table=WEB_TABLES["ETHUSDT"])


BAD = [{"margin": None}, {"margin": "0"}, {"margin": "-5"}, {"margin": "NaN"},
       {"margin": "Infinity"}, {"risk_percent": "2", "capital": "1000", "stop": "39000"},
       {"margin": None, "risk_percent": "2", "capital": "1000"},
       {"margin": None, "risk_percent": "2", "stop": "39000"},
       {"margin": None, "risk_percent": "100.01", "capital": "1000", "stop": "39000"},
       {"leverage": 0}, {"leverage": 1001}, {"leverage": 2.5}, {"leverage": True},
       {"entry": "0"}, {"entry": "1e400"}, {"side": "BUY"}, {"la": 1}]
BODY = {"symbol": "BTCUSDT", "side": "LONG", "entry": "40000", "leverage": 20, "margin": "100"}


@pytest.mark.parametrize("over", BAD)
def test_bad_input_is_rejected(over):  # 5-C31
    with pytest.raises(ValidationError):
        TradeIdea.model_validate(BODY | over)


# --- API ------------------------------------------------------------------------------------------


@contextmanager
def server(repo):
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(repo, cfg, binance_env="TESTNET")
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        def post(**over):
            return c.post("/api/risk/calc", json=BODY | over)

        assert post().status_code == 401
        c.post("/api/auth/login", json={"password": PASSWORD})
        yield c, post


def test_api_without_exchange_rules_says_so(sqlite_file_repo):
    with server(sqlite_file_repo) as (_, post):
        assert post().json() == {"missing": "NO_RULES", "refused": None, "result": None}


def test_api(pg_repo):
    with server(pg_repo) as (client, post):
        check_api(client, post, pg_repo)


def check_api(client, post, repo):
    RulesStore(repo).save(BinanceEnv.MAINNET, real_rules(), T0)
    v = post(stop="39000").json()
    assert (v["missing"], v["refused"]) == (None, None)
    assert (D(v["result"]["liquidation"]), D(v["result"]["breakeven"])) == (
        D("38152.7"), D("40040.1"))
    assert post(stop="41000").json()["refused"] == {"reason": "STOP_WRONG_SIDE", "need": None}
    assert post(symbol="ETHUSDT").json()["missing"] == "NO_RULES"
    for bad in ({"symbol": "DOGEUSDT"}, {"margin": "NaN"}, {"entry": None}, {"leverage": 0}):
        assert post(**bad).status_code == 422
    evil = client.post("/api/risk/calc", json=BODY, headers={"Origin": "https://evil.test"})
    assert evil.status_code == 403
    # Chỉ tính: không tạo hồ sơ, không để lại gì.
    assert client.get("/api/risk").json()["profile"] is None
