"""EXE-01: gửi lệnh chỉ tới sàn demo; phân biệt chắc chắn không có lệnh với không biết."""

from __future__ import annotations

import ast
import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
import pytest
from binance_gateway.clock import ServerClock
from binance_gateway.errors import (
    ClockNotSyncedError,
    ForbiddenEndpointError,
    GatewayError,
    IpBannedError,
    RateLimitedError,
)
from binance_gateway.ratelimit import RateGuard
from binance_gateway.signing import sign

from binance_orders import client as client_mod
from binance_orders.client import ALLOWED, DEMO_HOST, RECV_WINDOW_MS, DemoOrderClient
from binance_orders.confirm import MARGIN_MS, confirm
from binance_orders.errors import NotSentError, OrderRejectedError, OutcomeUnknownError

D = Decimal
T0 = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
MS0 = int(T0.timestamp() * 1000)
KEY, SECRET = "k" * 64, "s" * 64


class Key:
    def __init__(self, v: str) -> None:
        self._v = v

    def reveal(self) -> str:
        return self._v


class Clock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> datetime:
        return self.t


def order(**over):
    return {"orderId": 7, "clientOrderId": "ct-1", "symbol": "ETHUSDT", "side": "BUY",
            "status": "FILLED", "origQty": "0.014", "executedQty": "0.014", "avgPrice": "1550.12",
            "reduceOnly": False, "updateTime": MS0} | over


def algo(**over):
    return {"algoId": 9, "clientAlgoId": "ct-sl", "algoType": "CONDITIONAL",
            "orderType": "STOP_MARKET", "symbol": "ETHUSDT", "side": "SELL", "algoStatus": "NEW",
            "triggerPrice": "1519.10", "closePosition": True, "reduceOnly": True, "quantity": "0",
            "workingType": "MARK_PRICE", "priceProtect": False, "createTime": MS0,
            "updateTime": MS0} | over


def make(handler, *, offset: int | None = 0):
    clock, sent = Clock(), []
    sc = ServerClock(clock)
    if offset is not None:
        sc.record(T0, MS0 + offset, T0)
    guard = RateGuard(clock)

    def h(req: httpx.Request) -> httpx.Response:
        sent.append(req)
        out = handler(req) if callable(handler) else handler
        if isinstance(out, Exception):
            raise out
        return out if isinstance(out, httpx.Response) else httpx.Response(200, json=out)

    cl = DemoOrderClient(Key(KEY), Key(SECRET), guard=guard, server_clock=sc,
                         transport=httpx.MockTransport(h))
    return cl, sent, clock, guard


def q(req: httpx.Request) -> dict[str, str]:
    return dict(parse_qsl(req.url.query.decode()))


def buy(cl, **kw):
    return cl.market("ETHUSDT", "BUY", D("0.014"), "ct-1", **({"reduce_only": False} | kw))


# --- chỉ sàn demo ----------------------------------------------------------------------------

SRC = Path(client_mod.__file__).parent


def strings(tree: ast.AST) -> list[str]:
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
            and isinstance(n.value, str) and id(n) not in docs]


def test_source_knows_no_other_host():
    hosts = [(f.name, s) for f in SRC.rglob("*.py")
             for s in strings(ast.parse(f.read_text(encoding="utf-8")))
             if "binance.com" in s or "://" in s or "binancefuture" in s]
    assert hosts == [("client.py", "demo-fapi.binance.com"), ("client.py", "https://")]
    assert DEMO_HOST == "demo-fapi.binance.com"


def test_source_reads_no_environment_and_client_takes_no_address():
    import inspect
    for f in SRC.rglob("*.py"):
        assert "environ" not in f.read_text(encoding="utf-8"), f.name
    assert set(inspect.signature(DemoOrderClient.__init__).parameters) == {
        "self", "api_key", "api_secret", "guard", "server_clock", "transport"}


def test_changed_host_is_refused_before_sending(monkeypatch):
    # Có ai sửa cách ghép địa chỉ thì lần so cuối vẫn chặn.
    cl, sent, *_ = make(order())
    real = cl._http.build_request
    monkeypatch.setattr(cl._http, "build_request", lambda m, u, **k: real(
        m, u.replace("demo-fapi", "fapi"), **k))
    with pytest.raises(ForbiddenEndpointError, match="NOT_DEMO_HOST"):
        buy(cl)
    assert sent == []


def test_every_call_goes_to_the_demo_exchange():
    cl, sent, *_ = make(lambda r: {
        "/fapi/v1/marginType": {"code": 200, "msg": "success"},
        "/fapi/v1/leverage": {"leverage": 10, "symbol": "ETHUSDT", "maxNotionalValue": "1"},
        "/fapi/v1/order": order(),
        "/fapi/v1/algoOrder": algo() if r.method != "DELETE" else
        {"algoId": 9, "clientAlgoId": "ct-sl", "code": "200", "msg": "success"}}[r.url.path])
    cl.set_isolated("ETHUSDT")
    cl.set_leverage("ETHUSDT", 10)
    buy(cl)
    cl.order("ETHUSDT", "ct-1")
    cl.stop("ETHUSDT", "SELL", D("1519.10"), "ct-sl")
    cl.stop_state("ct-sl")
    assert cl.cancel_stop("ct-sl") is True
    assert {(r.method, r.url.path) for r in sent} == set(ALLOWED)
    for r in sent:
        assert (r.url.scheme, r.url.host) == ("https", "demo-fapi.binance.com")
        assert r.headers["X-MBX-APIKEY"] == KEY
        body, sig = r.url.query.decode().rsplit("&signature=", 1)
        assert sig == sign(body, SECRET) and q(r)["recvWindow"] == str(RECV_WINDOW_MS)


def test_allowed_calls_are_exactly_these():
    assert set(ALLOWED) == {
        ("POST", "/fapi/v1/leverage"), ("POST", "/fapi/v1/marginType"),
        ("POST", "/fapi/v1/order"), ("GET", "/fapi/v1/order"),
        ("POST", "/fapi/v1/algoOrder"), ("GET", "/fapi/v1/algoOrder"),
        ("DELETE", "/fapi/v1/algoOrder")}


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/fapi/v1/batchOrders"), ("DELETE", "/fapi/v1/order"), ("POST", "/fapi/v1/listenKey"),
    ("POST", "/sapi/v1/capital/withdraw/apply"), ("PUT", "/fapi/v1/order"),
    ("POST", "/fapi/v1/positionMargin")])
def test_other_calls_are_refused_before_sending(method, path):
    cl, sent, *_ = make(order())
    with pytest.raises(ForbiddenEndpointError):
        cl._call(method, path, ())
    assert sent == []


# --- nội dung gửi đi -------------------------------------------------------------------------

def test_entry_order_fields():
    cl, sent, *_ = make(order())
    got = buy(cl)
    assert {k: v for k, v in q(sent[0]).items() if k != "signature"} == {
        "symbol": "ETHUSDT", "side": "BUY", "type": "MARKET", "quantity": "0.014",
        "reduceOnly": "false", "newClientOrderId": "ct-1", "newOrderRespType": "RESULT",
        "recvWindow": "3000", "timestamp": str(MS0)}
    assert (got.filled, got.avg_price, got.done) == (D("0.014"), D("1550.12"), True)


def test_closing_order_is_reduce_only():
    cl, sent, *_ = make(order(side="SELL", reduceOnly=True))
    cl.market("ETHUSDT", "SELL", D("0.014"), "ct-1", reduce_only=True)
    assert q(sent[0])["reduceOnly"] == "true"


def test_stop_uses_mark_price_without_price_protection():
    cl, sent, *_ = make(algo())
    got = cl.stop("ETHUSDT", "SELL", D("1519.10"), "ct-sl")
    f = q(sent[0])
    assert (f["workingType"], f["priceProtect"], f["closePosition"], f["type"], f["algoType"]) == (
        "MARK_PRICE", "false", "true", "STOP_MARKET", "CONDITIONAL")
    assert f["triggerPrice"] == "1519.10"
    assert "quantity" not in f and "reduceOnly" not in f  # sàn cấm đi cùng closePosition
    assert got.waiting and got.close_position


def test_stop_with_quantity_is_reduce_only():
    cl, sent, *_ = make(algo(closePosition=False, quantity="0.014"))
    got = cl.stop("ETHUSDT", "SELL", D("1519.10"), "ct-sl", qty=D("0.014"))
    f = q(sent[0])
    assert (f["quantity"], f["reduceOnly"]) == ("0.014", "true") and "closePosition" not in f
    assert got.qty == D("0.014")


def test_small_numbers_are_not_sent_in_scientific_form():
    cl, sent, *_ = make(order(origQty="0.0000001"))
    cl.market("ETHUSDT", "BUY", D("1E-7"), "ct-1", reduce_only=False)
    assert q(sent[0])["quantity"] == "0.0000001"


@pytest.mark.parametrize("bad", [0.014, "0.014", D(0), D("-1"), D("NaN"), D("Infinity"), 1, None])
def test_bad_quantity_is_not_sent(bad):
    cl, sent, *_ = make(order())
    with pytest.raises(ValueError):
        cl.market("ETHUSDT", "BUY", bad, "ct-1", reduce_only=False)
    with pytest.raises(ValueError):
        cl.stop("ETHUSDT", "SELL", bad, "ct-sl")
    assert sent == []


@pytest.mark.parametrize(("symbol", "side", "cid", "reduce"), [
    ("ethusdt", "BUY", "a", False), ("ETHUSDT&x=1", "BUY", "a", False), ("", "BUY", "a", False),
    ("ETHUSDT", "LONG", "a", False), ("ETHUSDT", "BUY", "", False),
    ("ETHUSDT", "BUY", "a" * 37, False), ("ETHUSDT", "BUY", "có dấu", False),
    ("ETHUSDT", "BUY", "a b", False), ("ETHUSDT", "BUY", "a", None)])
def test_bad_order_input_is_not_sent(symbol, side, cid, reduce):
    cl, sent, *_ = make(order())
    with pytest.raises(ValueError):
        cl.market(symbol, side, D(1), cid, reduce_only=reduce)
    assert sent == []


@pytest.mark.parametrize("lev", [0, 126, -1, True, 10.0, "10", D(10)])
def test_bad_leverage_is_not_sent(lev):
    cl, sent, *_ = make(order())
    with pytest.raises(ValueError):
        cl.set_leverage("ETHUSDT", lev)
    assert sent == []


def test_leverage_answer_must_match():
    cl, *_ = make({"leverage": 20, "symbol": "ETHUSDT"})
    with pytest.raises(OrderRejectedError, match="LEVERAGE_NOT_SET"):
        cl.set_leverage("ETHUSDT", 10)


def test_already_isolated_is_fine_but_other_refusals_are_not():
    def refuse(code):
        return httpx.Response(400, json={"code": code, "msg": "x"})
    make(refuse(-4046))[0].set_isolated("ETHUSDT")
    with pytest.raises(OrderRejectedError, match="POSITION_EXISTS"):
        make(refuse(-4048))[0].set_isolated("ETHUSDT")


# --- ba kết cục ------------------------------------------------------------------------------

@pytest.mark.parametrize(("status", "body", "code"), [
    (400, {"code": -2019, "msg": "Margin is insufficient."}, "MARGIN_NOT_SUFFICIENT"),
    (400, {"code": -2021, "msg": "x"}, "WOULD_TRIGGER_NOW"),
    (400, {"code": -4164, "msg": "x"}, "MIN_NOTIONAL"),
    (400, {"code": -4130, "msg": "x"}, "CLOSE_STOP_EXISTS"),
    (400, {"code": -4509, "msg": "x"}, "NO_POSITION"),
    (400, {"code": -9999, "msg": "x"}, "BINANCE_-9999"),
    (400, {"code": -1021, "msg": "x"}, "TIMESTAMP_OUT_OF_WINDOW"),
    (401, {"code": -2015, "msg": "x"}, "KEY_REJECTED"),
    (503, {"code": -1008, "msg": "Request throttled"}, "OVERLOADED"),
    (503, {"msg": "Service Unavailable."}, "SERVICE_UNAVAILABLE")])
def test_refused_for_sure(status, body, code):
    cl, *_ = make(httpx.Response(status, json=body))
    with pytest.raises(OrderRejectedError) as e:
        buy(cl)
    assert e.value.code == code and e.value.http_status == status


@pytest.mark.parametrize("answer", [
    httpx.ReadTimeout("x"), httpx.WriteTimeout("x"), httpx.ReadError("x"),
    httpx.RemoteProtocolError("x"), httpx.WriteError("x"),
    httpx.Response(503, json={"msg": "Unknown error, please check your request or try again "
                                     "later."}),
    httpx.Response(503, text="<html>"), httpx.Response(500, json={"code": -1000, "msg": "x"}),
    httpx.Response(502, text=""), httpx.Response(504, text=""),
    httpx.Response(408, json={"code": -1007, "msg": "x"}), httpx.Response(408, text=""),
    # Mã "bị từ chối" đi kèm 408 hoặc 5xx: không tin là đã từ chối.
    httpx.Response(408, json={"code": -2019, "msg": "x"}),
    httpx.Response(500, json={"code": -2019, "msg": "x"}),
    httpx.Response(400, json={"code": -1007, "msg": "x"}),
    httpx.Response(400, json={"code": -1006, "msg": "x"}),
    httpx.Response(400, json={"code": -1000, "msg": "x"}),
    httpx.Response(400, json={"code": -1001, "msg": "x"}),
    httpx.Response(400, json={"code": "-2019"}), httpx.Response(400, json={"code": True}),
    httpx.Response(403, text="<html>"), httpx.Response(302, headers={"Location": "https://x.y"}),
    httpx.Response(200, text="<html>"), httpx.Response(200, content=b"\xff\xfe\x00")])
def test_unknown_outcome_is_never_called_a_refusal(answer):
    cl, sent, *_ = make(answer)
    with pytest.raises(OutcomeUnknownError) as e:
        buy(cl)
    assert e.value.expires_ms == MS0 + RECV_WINDOW_MS
    assert len(sent) == 1  # không tự gửi lại


@pytest.mark.parametrize("err", [httpx.ConnectError("x"), httpx.ConnectTimeout("x"),
                                 httpx.PoolTimeout("x")])
def test_no_connection_means_nothing_was_sent(err):
    cl, *_ = make(err)
    with pytest.raises(NotSentError):
        buy(cl)


@pytest.mark.parametrize("body", [
    [], {}, order(clientOrderId="other"), order(symbol="BTCUSDT"), order(side="SELL"),
    order(executedQty=0.014), order(executedQty="abc"), order(executedQty="NaN"),
    order(executedQty="-1"), order(orderId="7"), order(orderId=True), order(status=None),
    order(reduceOnly="false"), {k: v for k, v in order().items() if k != "executedQty"}])
def test_accepted_but_unreadable_is_unknown(body):
    cl, *_ = make(lambda r: body)
    with pytest.raises(OutcomeUnknownError, match="ECHO_MISMATCH") as e:
        buy(cl)
    assert e.value.expires_ms is None


@pytest.mark.parametrize("body", [
    algo(triggerPrice="1519.2"), algo(triggerPrice=1519.1), algo(closePosition="true"),
    algo(side="BUY"), algo(clientAlgoId="x"), algo(algoStatus=None)])
def test_stop_answer_must_match(body):
    cl, *_ = make(body)
    with pytest.raises(OutcomeUnknownError):
        cl.stop("ETHUSDT", "SELL", D("1519.10"), "ct-sl")


@pytest.mark.parametrize("status", ["TRIGGERING", "TRIGGERED", "CANCELED", "EXPIRED", "FINISHED",
                                    "REJECTED", "LẠ"])
def test_only_a_waiting_stop_counts(status):
    cl, *_ = make(algo(algoStatus=status))
    got = cl.stop_state("ct-sl")
    assert got is not None and not got.waiting


def test_partial_fill_and_missing_average_price():
    got = make(order(status="PARTIALLY_FILLED", executedQty="0.004"))[0].order("ETHUSDT", "ct-1")
    assert (got.filled, got.done) == (D("0.004"), False)
    no_avg = {k: v for k, v in order().items() if k != "avgPrice"}
    assert make(no_avg)[0].order("ETHUSDT", "ct-1").avg_price is None
    nothing = make(order(executedQty="0", avgPrice="0.00"))[0].order("ETHUSDT", "ct-1")
    assert nothing.avg_price is None


def test_asking_for_an_order_that_does_not_exist():
    missing = httpx.Response(400, json={"code": -2013, "msg": "Order does not exist."})
    assert make(missing)[0].order("ETHUSDT", "ct-1") is None
    assert make(missing)[0].stop_state("ct-sl") is None
    for bad in (httpx.Response(401, json={"code": -2015, "msg": "x"}), httpx.ReadTimeout("x")):
        with pytest.raises(GatewayError):  # không hỏi được thì không phải "không có"
            make(bad)[0].order("ETHUSDT", "ct-1")
        with pytest.raises(GatewayError):
            make(bad)[0].stop_state("ct-sl")


def test_cancelling_a_stop_that_is_gone():
    gone = httpx.Response(400, json={"code": -2011, "msg": "Unknown order sent."})
    assert make(gone)[0].cancel_stop("ct-sl") is False
    with pytest.raises(OrderRejectedError):
        make(httpx.Response(401, json={"code": -2015}))[0].cancel_stop("ct-sl")
    for odd in ({}, [], {"clientAlgoId": "other"}):
        with pytest.raises(OutcomeUnknownError):
            make(lambda r, odd=odd: odd)[0].cancel_stop("ct-sl")


# --- giờ, giới hạn tần suất ------------------------------------------------------------------

@pytest.mark.parametrize("offset", [None, 1500, -1500])
def test_nothing_is_sent_when_the_clock_is_off(offset):
    cl, sent, *_ = make(order(), offset=offset)
    with pytest.raises(ClockNotSyncedError):
        buy(cl)
    assert sent == []


def test_timestamp_is_server_time():
    cl, sent, *_ = make(order(), offset=420)
    buy(cl)
    assert q(sent[0])["timestamp"] == str(MS0 + 420)


def test_429_backs_off_and_418_stops_for_good():
    cl, sent, clock, _ = make(httpx.Response(429, json={"code": -1015, "msg": "x"}))
    with pytest.raises(RateLimitedError):
        buy(cl)
    with pytest.raises(RateLimitedError, match="BACKING_OFF"):
        buy(cl, reduce_only=True)
    assert len(sent) == 1
    cl, sent, clock, guard = make(httpx.Response(418, json={"code": -1003, "msg": "x"}))
    with pytest.raises(IpBannedError):
        buy(cl)
    clock.t += timedelta(days=1)
    with pytest.raises(IpBannedError):
        buy(cl, reduce_only=True)
    assert len(sent) == 1 and guard.banned


def test_protective_calls_may_use_the_reserved_weight():
    cl, sent, _, guard = make(lambda r: algo() if "algo" in r.url.path else order(
        reduceOnly=q(r).get("reduceOnly") == "true"))
    guard.learn_limits([{"rateLimitType": "REQUEST_WEIGHT", "interval": "MINUTE",
                         "intervalNum": 1, "limit": 1000}])
    guard.after_response(200, {"x-mbx-used-weight-1m": "900"})
    with pytest.raises(RateLimitedError, match="NEAR_WEIGHT_LIMIT"):
        buy(cl)
    assert sent == []
    cl.stop("ETHUSDT", "SELL", D("1519.10"), "ct-sl")
    buy(cl, reduce_only=True)
    cl.order("ETHUSDT", "ct-1")
    assert len(sent) == 3
    guard.after_response(200, {"x-mbx-used-weight-1m": "1000"})
    with pytest.raises(RateLimitedError):  # hết giới hạn thật thì việc nào cũng dừng
        cl.order("ETHUSDT", "ct-1")


# --- hỏi lại khi không biết ------------------------------------------------------------------

class World:
    def __init__(self, *answers) -> None:
        self.ms, self.answers, self.asked = MS0, list(answers), []

    def now(self) -> int:
        return self.ms

    def pause(self, s: float) -> None:
        self.ms += int(s * 1000)

    def find(self):
        self.asked.append(self.ms)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a

    def run(self, expires: int | None = MS0 + 3000, **kw):
        return confirm(OutcomeUnknownError("TIMEOUT", expires_ms=expires), self.find,
                       now_ms=self.now, pause=self.pause, **kw)


def test_found_on_a_later_question():
    w = World(None, GatewayError("TIMEOUT"), None, "lệnh")
    assert w.run() == "lệnh" and len(w.asked) == 4


@pytest.mark.parametrize("expires", [MS0 + 3000, None])
def test_absent_only_after_the_order_can_no_longer_arrive(expires):
    w = World(None)
    assert w.run(expires) is None
    limit = MS0 + 3000 + MARGIN_MS
    assert w.asked[-1] >= limit and all(t < limit for t in w.asked[:-1])


def test_a_question_started_before_the_limit_does_not_count():
    # Hỏi lúc chưa hết hạn, trả lời về lúc đã hết hạn: chưa đủ để nói là không có.
    w = World(None)

    def slow():
        w.asked.append(w.ms)
        w.ms += 4000
        return None
    w.find = slow
    assert w.run() is None and len(w.asked) == 3


def test_order_that_shows_up_late_is_not_missed():
    w = World(None)
    w.find = lambda: "lệnh" if w.ms >= MS0 + 4500 else None
    assert w.run() == "lệnh"


@pytest.mark.parametrize("err", [GatewayError("NETWORK_ERROR"), IpBannedError("IP_BANNED"),
                                 RateLimitedError("BACKING_OFF"), ClockNotSyncedError("CLOCK")])
def test_never_calls_it_absent_when_the_exchange_cannot_be_asked(err):
    with pytest.raises(OutcomeUnknownError):
        World(err).run()


def test_clock_failure_while_asking_is_still_unknown():
    w = World(None)

    def now():
        if w.asked:
            raise ClockNotSyncedError("CLOCK_STALE")
        return MS0
    with pytest.raises(OutcomeUnknownError):
        confirm(OutcomeUnknownError("TIMEOUT", expires_ms=MS0), w.find, now_ms=now, pause=w.pause)


# --- không lộ khóa ---------------------------------------------------------------------------

def test_no_secret_in_logs_or_errors(caplog):
    caplog.set_level(logging.DEBUG)
    for a in (order(), httpx.ReadTimeout("x"), httpx.ConnectError("x"),
              httpx.Response(400, json={"code": -2019, "msg": f"key {KEY}"}),
              httpx.Response(418, json={"msg": "IP 1.2.3.4"})):
        try:
            buy(make(a)[0])
        except GatewayError as e:
            assert KEY not in repr(e) and "signature" not in repr(e) and "1.2.3.4" not in repr(e)
            assert e.__cause__ is None and e.__suppress_context__ or e.__context__ is None
    text = "\n".join(json.dumps(r.__dict__, default=str) for r in caplog.records
                     if r.name == "binance_orders")
    assert text and KEY not in text and "signature" not in text and "0.014" not in text


@pytest.mark.parametrize(("status", "fired", "waiting", "gone"), [
    ("NEW", "", True, False), ("CANCELED", "", False, True), ("EXPIRED", "", False, True),
    ("REJECTED", "", False, True), ("TRIGGERING", "", False, False),
    ("TRIGGERED", "88", False, False), ("FINISHED", "88", False, False),
    ("LA_LAM", "", False, False), ("CANCELED", "88", False, False)])
def test_a_stop_is_waiting_gone_or_fired(status, fired, waiting, gone):
    c, *_ = make(lambda r: httpx.Response(200, json=algo(algoStatus=status, actualOrderId=fired)))
    s = c.stop_state("ct-sl")
    assert (s.waiting, s.gone, s.fired_order) == (waiting, gone, int(fired) if fired else None)


@pytest.mark.parametrize("fired", ["x", "-1", "1.5", 88, True, ["1"], "²"])
def test_strange_fired_order_is_unknown(fired):
    c, *_ = make(lambda r: httpx.Response(200, json=algo(actualOrderId=fired)))
    with pytest.raises(OutcomeUnknownError):
        c.stop_state("ct-sl")


def test_asking_who_closed_by_order_number():
    c, sent, *_ = make(lambda r: httpx.Response(200, json=order(clientOrderId="autoclose-1")))
    assert c.order_by_id("ETHUSDT", 7).client_id == "autoclose-1"
    assert (sent[0].method, sent[0].url.path) == ("GET", "/fapi/v1/order")
    assert q(sent[0])["orderId"] == "7" and "origClientOrderId" not in q(sent[0])
    c, *_ = make(lambda r: httpx.Response(400, json={"code": -2013, "msg": "x"}))
    assert c.order_by_id("ETHUSDT", 7) is None
    for body in (order(orderId=8), order(symbol="BTCUSDT"), {}):
        c, *_ = make(lambda r, body=body: httpx.Response(200, json=body))
        with pytest.raises(OutcomeUnknownError):
            c.order_by_id("ETHUSDT", 7)
    c, sent, *_ = make(lambda r: httpx.Response(200, json=order()))
    for bad_id in (0, -1, True, "7", None):
        with pytest.raises(ValueError):
            c.order_by_id("ETHUSDT", bad_id)
    c2, *_ = make(lambda r: httpx.Response(400, json={"code": -1121, "msg": "x"}))
    with pytest.raises(OrderRejectedError):
        c2.order_by_id("ETHUSDT", 7)
    assert not sent
