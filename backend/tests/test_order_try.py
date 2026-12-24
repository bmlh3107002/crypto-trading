"""EXE-02: thử gửi lệnh trên sàn demo. Lỗi ở đâu cũng không được bỏ lại vị thế mà không nói."""

from __future__ import annotations

import io
import re
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from binance_gateway.errors import GatewayError

from crypto_trading.config.binance import BinanceCredentials
from crypto_trading.config.demo_trade import DemoTradeSetup, load_demo_trade
from crypto_trading.ops.order_try import (
    SETUP_TEXT,
    Trial,
    main,
    run_trial,
    smallest_qty,
)
from tests.demo_exchange import DemoExchange, bad

D = Decimal
KEY, SECRET = "Kd3" + "k" * 61, "Sd7" + "s" * 61
ENV = {"CT_DEMO_TRADE_API_KEY": KEY, "CT_DEMO_TRADE_API_SECRET": SECRET}
ORDER, ALGO = ("POST", "/fapi/v1/order"), ("POST", "/fapi/v1/algoOrder")
LOST = httpx.ReadTimeout("x")


def run(ex: DemoExchange, symbol="ETHUSDT", say="CO", env=ENV):
    out = io.StringIO()
    code = run_trial(env, symbol, out, ask=lambda q: say, clock=ex.clock, mono=ex.mono,
                     pause=ex.pause, transport=httpx.MockTransport(ex))
    return code, out.getvalue()


def entries(ex):
    return [p for p in ex.sent(*ORDER) if p["reduceOnly"] == "false"]


# --- chạy bình thường ------------------------------------------------------------------------

@pytest.mark.parametrize("symbol", ["ETHUSDT", "BTCUSDT"])
def test_full_run_leaves_nothing_behind(symbol):
    ex = DemoExchange()
    code, text = run(ex, symbol)
    assert code == 0, text
    assert ex.flat and "XONG." in text and "KHỚP" in text and "🚨" not in text
    assert ex.margin == {"marginType": "ISOLATED", "leverage": 10}
    assert [p["side"] for p in entries(ex)] == ["BUY", "BUY", "SELL"]  # lần 2 = hỏi trùng mã
    assert ex.t < 60


def test_every_position_gets_a_stop_right_after_the_fill():
    ex = DemoExchange()
    run(ex)
    writes = [(m, x, p) for m, x, p in ex.calls if m == "POST" and "rder" in x]
    for n in (1, 2):
        i = next(i for i, (_, _, p) in enumerate(writes)
                 if p.get("newClientOrderId", "").endswith(f"vao{n}"))
        assert writes[i + 1][1] == "/fapi/v1/algoOrder"
        assert writes[i + 1][2]["clientAlgoId"].endswith(f"sl{n}")


def test_stop_is_on_the_safe_side_and_on_the_price_step():
    for given, first, second in ((True, "1519.10", "1580.89"), (False, "1519.00", "1581.00")):
        ex = DemoExchange()
        ex.gives_avg_price = given
        run(ex)
        sl = {p["clientAlgoId"].split("-")[-1]: p for p in ex.sent(*ALGO)}
        # Mua khớp 1.550,10, bán khớp 1.549,90; cách 2 %, làm tròn về phía giá vào. Sàn demo thật
        # không trả giá khớp: lấy giá đánh dấu 1.550.
        assert (sl["sl1"]["side"], D(sl["sl1"]["triggerPrice"])) == ("SELL", D(first))
        assert (sl["sl2"]["side"], D(sl["sl2"]["triggerPrice"])) == ("BUY", D(second))


@pytest.mark.parametrize(("price", "want"), [("1550", "0.015"), ("22", "1.000"),
                                             ("1000000", "0.001")])
def test_smallest_quantity(price, want):
    from crypto_trading.contracts.symbol_rules import parse_rules
    rules = parse_rules(DemoExchange().info, "ETHUSDT")
    got = smallest_qty(rules, D(price))
    assert got == D(want) and got * D(price) >= rules.min_notional


def test_answers_follow_what_the_exchange_does():
    """``a`` trả lời y như sàn demo thật ngày 2026-12-24, ``b`` thì ngược lại."""
    a = DemoExchange()
    code, text = run(a)
    assert code == 0 and a.flat
    assert "Đặt SL trước khi có vị thế được không? KHÔNG" in text and "-4509" in text
    assert "Đặt SL đóng-hết mới khi SL cũ còn đó được không? KHÔNG" in text and "-4130" in text
    assert "Đặt thêm SL theo khối lượng khi SL đóng-hết còn đó được không? ĐƯỢC" in text
    assert "Gửi lại lệnh vào đã khớp, cùng mã, sàn có nhận không? ĐƯỢC" in text
    assert "Vị thế lúc này: 0.03 (0.015 là một lệnh" in text
    assert "SL có tự mất không? CÓ" in text and "giá khớp không có" in text
    b = DemoExchange()
    b.stop_needs_position = b.stop_dies_with_position = b.one_close_all = False
    b.unique_order_ids = b.gives_avg_price = True
    code, text = run(b)
    assert code == 0 and b.flat
    assert "Đặt SL trước khi có vị thế được không? ĐƯỢC" in text
    assert "Đặt SL đóng-hết mới khi SL cũ còn đó được không? ĐƯỢC" in text
    assert "cùng mã, sàn có nhận không? KHÔNG" in text and "SL có tự mất không? KHÔNG" in text


# --- chưa được gửi gì ------------------------------------------------------------------------

def nothing_sent(ex):
    return all(m == "GET" for m, *_ in ex.calls)


@pytest.mark.parametrize("say", ["", "co lẽ", "yes", "C O"])
def test_nothing_without_the_exact_word(say):
    ex = DemoExchange()
    code, text = run(ex, say=say)
    assert code == 1 and nothing_sent(ex) and "Không gửi gì." in text


@pytest.mark.parametrize("err", [EOFError, KeyboardInterrupt])
def test_closed_input_sends_nothing(err):
    ex, out = DemoExchange(), io.StringIO()

    def ask(_):
        raise err
    assert run_trial(ENV, "ETHUSDT", out, ask=ask, clock=ex.clock, mono=ex.mono, pause=ex.pause,
                     transport=httpx.MockTransport(ex)) == 1
    assert nothing_sent(ex)


def hedge(ex):
    ex.config["dualSidePosition"] = True


def multi(ex):
    ex.config["multiAssetsMargin"] = True


def odd_config(ex):
    del ex.config["dualSidePosition"]


def odd_config2(ex):
    ex.config["multiAssetsMargin"] = None


def held_other(ex):
    ex.moves.append((-1, "BTCUSDT", D("0.01")))


def waiting(ex):
    ex.fault["GET", "/fapi/v1/openOrders"] = [None, ("answer", httpx.Response(200, json=[{}]))]


def waiting_stop(ex):
    ex.algos.append({"symbol": "ETHUSDT", "clientAlgoId": "cua-ban", "algoStatus": "NEW",
                     "closePosition": True})


def poor(ex):
    ex.wallet = D(5)


def clock_off(ex):
    ex.ms = lambda: int(ex.clock().timestamp() * 1000) + 1500


def bad_key(ex):
    ex.fault["GET", "/fapi/v1/accountConfig"] = [("answer", bad(-2015, 401))]


def no_net(ex):
    ex.fault["GET", "/fapi/v1/time"] = [("drop", httpx.ConnectError("x"))]


def odd_positions(ex):
    ex.fault["GET", "/fapi/v3/positionRisk"] = [("answer", httpx.Response(200, json=[
        {"symbol": "ETHUSDT", "positionAmt": 0.0}]))]


def odd_rows(ex):
    ex.fault["GET", "/fapi/v3/positionRisk"] = [("answer", httpx.Response(200, json=["x"]))]


def halted(ex):
    import copy
    ex.info = copy.deepcopy(ex.info)
    for s in ex.info["symbols"]:
        s["status"] = "TRADING_HALT"


@pytest.mark.parametrize("spoil", [hedge, multi, odd_config, odd_config2, held_other, waiting,
                                   waiting_stop, poor, clock_off, bad_key, no_net,
                                   odd_positions, odd_rows, halted])
def test_stops_before_sending(spoil):
    ex = DemoExchange()
    spoil(ex)
    code, text = run(ex)
    assert code == 1 and nothing_sent(ex) and "Chưa gửi gì." in text, text


def test_clock_problem_is_said_plainly():
    ex = DemoExchange()
    clock_off(ex)
    assert "Đồng hồ máy lệch với sàn (SKEW_TOO_HIGH)" in run(ex)[1]


def test_no_entry_when_leverage_or_margin_does_not_stick():
    for path in ("/fapi/v1/leverage", "/fapi/v1/marginType"):
        ex = DemoExchange()
        ex.fault["POST", path] = [("drop", httpx.ReadTimeout("x"))]
        code, text = run(ex)
        assert code == 1 and entries(ex) == [] and "chưa vào lệnh" in text
        ex = DemoExchange()  # sàn đã đặt, chỉ mất câu trả lời: đọc lại thấy đúng thì đi tiếp
        ex.fault["POST", path] = [("lost", httpx.ReadTimeout("x"))]
        assert run(ex)[0] == 0


# --- vào lệnh trục trặc ----------------------------------------------------------------------

def test_entry_accepted_but_answer_lost():
    ex = DemoExchange()
    ex.fault[ORDER] = [("lost", LOST)]
    code, text = run(ex)
    assert code == 0 and ex.flat and "Chưa biết sàn đã nhận chưa" in text
    assert len([p for p in entries(ex) if p["newClientOrderId"].endswith("vao1")]) == 2


def test_entry_never_arrived_is_not_sent_again():
    ex = DemoExchange()
    ex.fault[ORDER] = [("drop", LOST)]
    code, text = run(ex)
    assert code == 1 and ex.flat and len(ex.sent(*ORDER)) == 1
    assert "Sàn không nhận" in text and "sàn đã sạch" in text


@pytest.mark.parametrize("err", [bad(-2019), bad(-2015, 401), bad(-1008, 503)])
def test_entry_refused(err):
    ex = DemoExchange()
    ex.fault[ORDER] = [("answer", err)]
    code, _ = run(ex)
    assert code == 1 and ex.flat and len(ex.sent(*ORDER)) == 1


def test_entry_that_lands_after_the_network_died_is_still_closed():
    # Gửi xong mất mạng, hỏi lại mãi không được, rồi mạng về: lệnh đã khớp phải bị đóng.
    ex = DemoExchange()
    ex.fault[ORDER] = [("lost", LOST)]
    ex.fault["GET", "/fapi/v1/order"] = [None] + [("drop", LOST)] * 400
    code, text = run(ex)
    assert code == 1 and ex.flat and "🚨" not in text
    assert ex.sent(*ORDER)[-1]["reduceOnly"] == "true"


def test_position_shown_late_is_not_taken_for_empty():
    ex = DemoExchange()
    ex.position_lag = 4.0
    ex.fault[ALGO] = [None, ("answer", bad(-2021))]  # SL đầu tiên bị từ chối → phải đóng ngay
    code, text = run(ex)
    assert code == 1 and ex.flat, text


# --- không có SL -----------------------------------------------------------------------------

@pytest.mark.parametrize("fail", [("answer", bad(-2021)), ("answer", bad(-4130)),
                                  ("drop", httpx.ConnectError("x")), ("drop", LOST)])
def test_no_stop_means_close_at_once(fail):
    ex = DemoExchange()
    ex.fault[ALGO] = [None, fail]
    code, text = run(ex)
    assert code == 1 and ex.flat and "DỪNG" in text
    # Chỉ một lần vào; sau đó là lệnh đóng.
    assert [p["reduceOnly"] for p in ex.sent(*ORDER)] == ["false", "true"]


def test_stop_answer_lost_but_stop_is_there():
    ex = DemoExchange()
    ex.fault[ALGO] = [None, ("lost", LOST)]
    assert run(ex)[0] == 0 and ex.flat


def test_stop_accepted_but_never_listed_means_close():
    ex = DemoExchange()
    seen = {"n": 0}

    def hide(method, path, p):
        if path == "/fapi/v1/openAlgoOrders" and any(q != 0 for q in ex.amt.values()):
            seen["n"] += 1
            ex.fault["GET", path] = [("answer", httpx.Response(200, json=[]))]
    ex.on_call = hide
    code, text = run(ex)
    assert code == 1 and "Quá 5 giây" in text and seen["n"] > 1 and ex.flat
    filled = next(t for t, _, q in ex.moves if q != 0)
    closed = next(t for t, _, q in ex.moves if t > filled and q == 0)
    assert closed - filled < 7


def test_first_stop_lost_during_the_questions_means_close():
    ex = DemoExchange()

    def kill(method, path, p):
        if (method, path) == ORDER and len(entries(ex)) == 2:
            for a in ex.algos:
                a["algoStatus"] = "EXPIRED"
    ex.on_call = kill
    code, text = run(ex)
    assert code == 1 and ex.flat and "SL đầu tiên không còn" in text


# --- đóng trục trặc --------------------------------------------------------------------------

def closes(ex):
    return [p for p in ex.sent(*ORDER) if p["reduceOnly"] == "true"]


def fail_closing(ex, *faults):
    """Đặt lỗi vào đúng các lệnh đóng."""
    todo = list(faults)

    def hook(method, path, p):
        if (method, path) == ORDER and p["reduceOnly"] == "true" and todo:
            ex.fault[ORDER] = [todo.pop(0)]
    ex.on_call = hook


@pytest.mark.parametrize("fault", [
    ("lost", LOST), ("drop", LOST), ("drop", httpx.ConnectError("x")), ("answer", bad(-1000, 500)),
    ("answer", httpx.Response(503, text="")), ("answer", bad(-2022))])
def test_closing_keeps_trying(fault):
    ex = DemoExchange()
    fail_closing(ex, fault, fault)
    code, text = run(ex)
    assert code == 0 and ex.flat, text


def test_reduce_only_conflict_clears_the_stops_then_closes():
    ex = DemoExchange()

    def hook(method, path, p):
        if (method, path) == ORDER and p["reduceOnly"] == "true" \
                and any(a["algoStatus"] == "NEW" for a in ex.algos):
            ex.fault[ORDER] = [("answer", bad(-2022))]
    ex.on_call = hook
    assert run(ex)[0] == 0 and ex.flat


def test_one_empty_answer_is_not_proof_of_an_empty_account():
    ex, told = DemoExchange(), []
    real = ex.new_order

    def refuse_at_first(p):  # giữ vị thế mở tới lúc sàn trả về rỗng
        early = p["reduceOnly"] == "true" and not told
        return bad(-2019) if early else real(p)

    def hook(method, path, p):
        if path == "/fapi/v3/positionRisk" and ex.amt["ETHUSDT"] and closes(ex) \
                and ex.t > ex.moves[-1][0] + 7 and not told:
            told.append(1)
            ex.fault["GET", path] = [("answer", httpx.Response(200, json=[]))]
    ex.new_order, ex.on_call = refuse_at_first, hook
    ex.fault[ALGO] = [None, ("answer", bad(-2021))]
    code, text = run(ex)
    assert told and code == 1 and ex.flat, text


def test_laptop_wakes_up_while_holding():
    ex = DemoExchange()

    def hook(method, path, p):
        if len(ex.sent(*ALGO)) > 1 and ex.amt["ETHUSDT"] and not ex.slept:
            ex.slept = 1800.0  # số đo giờ thành quá cũ: phải đo lại rồi mới ký được lệnh đóng
    ex.on_call = hook
    code, text = run(ex)
    assert ex.slept and code == 1 and ex.flat and "🚨" not in text, text


def test_cannot_close_says_so_loudly():
    ex = DemoExchange()

    def cut(method, path, p):
        if closes(ex):
            ex.fault[method, path] = [("drop", httpx.ConnectError("x"))]
    ex.on_call = cut
    code, text = run(ex)
    assert code == 3 and "🚨 CÓ THỂ CÒN LỆNH ETHUSDT" in text and "XONG." not in text
    assert "không còn vị thế, không còn SL" not in text


def test_ban_while_holding_says_so_and_stops_calling():
    ex = DemoExchange()
    fail_closing(ex, ("answer", httpx.Response(418, json={"code": -1003, "msg": "x"})))
    code, text = run(ex)
    assert code == 3 and "418" in text and "🚨" in text
    assert len(closes(ex)) == 1 and ex.calls[-1][:2] == ORDER


def test_429_while_closing_waits_then_closes():
    ex = DemoExchange()
    fail_closing(ex, ("answer", httpx.Response(429, json={"code": -1003, "msg": "x"})))
    code, _ = run(ex)
    assert code == 0 and ex.flat


@pytest.mark.parametrize("at", range(2, 34))
def test_ctrl_c_or_a_bug_anywhere_still_closes(at):
    for err in (KeyboardInterrupt(), RuntimeError("lỗi code")):
        ex = DemoExchange()
        n = {"writes": 0, "on": False}

        def hook(method, path, p, n=n, err=err):
            n["on"] |= method != "GET"
            if n["on"]:
                n["writes"] += 1
                if n["writes"] == at:
                    raise err
        ex.on_call = hook
        code, text = run(ex)
        assert ex.flat or code == 3, (at, err, text)
        assert code in (0, 1, 3)
        if code == 3:
            assert "🚨" in text


def test_second_ctrl_c_while_closing_warns():
    ex = DemoExchange()

    def hook(method, path, p):
        if closes(ex):
            raise KeyboardInterrupt
    ex.on_call = hook
    code, text = run(ex)
    assert code == 3 and "🚨" in text


def test_screen_closed_midway_still_closes_the_position():
    ex = DemoExchange()

    class Pipe(io.StringIO):
        def write(self, s):
            if entries(ex):
                raise BrokenPipeError
            return super().write(s)
    assert run_trial(ENV, "ETHUSDT", Pipe(), ask=lambda q: "CO", clock=ex.clock, mono=ex.mono,
                     pause=ex.pause, transport=httpx.MockTransport(ex)) == 0
    assert ex.flat


def test_stop_hit_while_holding_is_not_reopened():
    ex = DemoExchange()

    def hook(method, path, p):
        if path == "/fapi/v1/openAlgoOrders" and len(entries(ex)) == 2 and ex.amt["ETHUSDT"]:
            ex.fill("ETHUSDT", "SELL", ex.amt["ETHUSDT"], True)
            for a in ex.algos:
                a["algoStatus"] = "FINISHED"
    ex.on_call = hook
    code, _ = run(ex)
    assert code == 1 and ex.flat and closes(ex) == []


def test_other_stops_are_never_cancelled():
    ex = DemoExchange()

    def hook(method, path, p):
        if (method, path) == ORDER and len(ex.algos) < 5 and \
                not any(a["clientAlgoId"] == "cua-ban" for a in ex.algos):
            ex.algos.append({"algoId": 1, "symbol": "ETHUSDT", "clientAlgoId": "cua-ban",
                             "algoStatus": "NEW", "closePosition": False, "side": "SELL",
                             "quantity": "0.001", "triggerPrice": "1"})
    ex.on_call = hook
    assert run(ex)[0] == 0
    assert [a["algoStatus"] for a in ex.algos if a["clientAlgoId"] == "cua-ban"] == ["NEW"]


# --- đối chiếu -------------------------------------------------------------------------------

def numbers(text, label):
    line = next(x for x in text.splitlines() if x.strip().startswith(label))
    return [D(n) for n in re.findall(r"-?\d+\.\d+", line)]


def test_reconcile_matches_hand_math():
    ex = DemoExchange()
    _, text = run(ex)
    # Vòng 1: mua 2 × 0,015 ở 1.550,10, bán ở 1.549,90 → −0,006. Vòng 2: bán 0,015 ở 1.549,90, mua
    # lại 1.550,10 → −0,003. Tổng −0,009. Giá trị 0,045 × (1.550,10 + 1.549,90) = 139,5; phí 0,04 %.
    assert numbers(text, "Lãi lỗ bot tính") == [D("-0.0090"), D("-0.0090")]
    assert numbers(text, "Phí")[0] == D("0.0558")
    assert numbers(text, "Số dư ví đổi") == [D("-0.0648"), D("-0.0648")]


@pytest.mark.parametrize("spoil", ["pnl", "wallet", "price"])
def test_reconcile_reports_a_mismatch(spoil):
    ex = DemoExchange()

    def hook(method, path, p):
        if path == "/fapi/v1/userTrades":
            if spoil == "pnl":
                ex.trades[0]["realizedPnl"] = "0.02"
            elif spoil == "price":
                ex.trades[0]["price"] = "1551.10"
            else:
                ex.wallet += D("0.02")
    ex.on_call = hook
    _, text = run(ex)
    assert "LỆCH" in text and "KHỚP" not in text


def test_reconcile_without_data_is_not_a_success():
    ex = DemoExchange()
    ex.fault["GET", "/fapi/v1/userTrades"] = [("answer", httpx.Response(200, json=[{"qty": 1}]))]
    code, text = run(ex)
    assert code == 1 and ex.flat and "Chưa đối chiếu được" in text


# --- khóa, câu lệnh --------------------------------------------------------------------------

def test_key_setup():
    ok = load_demo_trade(ENV)
    assert isinstance(ok, BinanceCredentials) and ok.api_key.reveal() == KEY
    S = DemoTradeSetup
    k, s = "CT_DEMO_TRADE_API_KEY", "CT_DEMO_TRADE_API_SECRET"
    for env, want in (
        ({}, S.NO_KEY), ({k: KEY}, S.NO_SECRET), ({k: "ngắn", s: SECRET}, S.BAD_KEY),
        ({k: KEY, s: "có dấu cách " * 4}, S.BAD_SECRET), ({k: KEY, s: KEY}, S.SAME_VALUES),
        (ENV | {"CT_BINANCE_ENV": "MAINNET", "CT_BINANCE_API_KEY": KEY}, S.REAL_KEY),
        (ENV | {"CT_ACCOUNT_ENV": "MAINNET", "CT_ACCOUNT_API_KEY": KEY}, S.REAL_KEY),
        (ENV | {"CT_ACCOUNT_API_KEY": KEY}, S.REAL_KEY),  # không ghi môi trường: coi là thật
    ):
        assert load_demo_trade(env) is want
        ex = DemoExchange()
        code, text = run(ex, env=env)
        assert code == 2 and ex.calls == [] and SETUP_TEXT[want] in text
        assert KEY not in text and SECRET not in text
    assert set(SETUP_TEXT) == set(S)
    same_demo = ENV | {"CT_ACCOUNT_ENV": "TESTNET", "CT_ACCOUNT_API_KEY": KEY}
    assert isinstance(load_demo_trade(same_demo), BinanceCredentials)


def test_a_key_pasted_with_junk_is_still_hidden():
    from crypto_trading.ops.logging import redact
    raw = "Zq9" + "w" * 40 + "-"
    assert load_demo_trade({"CT_DEMO_TRADE_API_KEY": raw}) is DemoTradeSetup.BAD_KEY
    assert raw not in redact(f"khóa {raw}")


def test_no_key_in_output_or_logs(caplog):
    caplog.set_level("DEBUG")
    ex = DemoExchange()
    ex.fault[ORDER] = [("lost", LOST)]
    _, text = run(ex)
    seen = text + "".join(str(r.__dict__) for r in caplog.records if "binance" in r.name)
    assert KEY not in seen and SECRET not in seen and "signature" not in seen


@pytest.mark.parametrize("argv", [[], ["check"], ["thu", "XAUUSDT"], ["thu", "ETHUSDT", "x"]])
def test_wrong_usage(argv, capsys):
    assert main(argv, ENV) == 2
    assert "Cách dùng" in capsys.readouterr().err


def test_command_without_keys(capsys):
    assert main(["thu"], {}) == 2
    assert "thiếu CT_DEMO_TRADE_API_KEY" in capsys.readouterr().out


def test_trial_never_talks_to_another_host():
    ex = DemoExchange()
    keys = load_demo_trade(ENV)
    t = Trial(keys, "ETHUSDT", io.StringIO(), transport=httpx.MockTransport(ex), clock=ex.clock,
              mono=ex.mono, pause=ex.pause)
    assert t.read.base_url == "https://demo-fapi.binance.com"
    with pytest.raises(GatewayError):
        t.orders._call("POST", "/fapi/v1/batchOrders", ())
    t.close()


def test_who_may_reach_the_order_package():
    """Chỉ phần tự đánh trên sàn demo. Thẻ Kiểm lệnh, phần đọc tài khoản thật, chiến lược và phân
    tích không có đường nào tới chỗ gửi lệnh."""
    import crypto_trading
    root = Path(crypto_trading.__file__).parent

    def users(name: str) -> set[str]:
        return {f.relative_to(root).as_posix() for f in root.rglob("*.py")
                if name in f.read_text(encoding="utf-8")}
    assert users("binance_orders") == {"ops/order_try.py", "execution/desk.py",
                                       "execution/keeper.py"}
    assert users("DemoDesk") == {"execution/desk.py", "execution/keeper.py", "execution/auto.py",
                                 "execution/bot.py", "api/app.py", "api/main.py"}
    assert {f for f in users("crypto_trading.execution") if not f.startswith("execution/")} == {
        "api/app.py", "api/main.py", "api/bot.py", "notify/bot_trades.py"}
    assert users("ops.order_try") <= {"ops/order_try.py"}
