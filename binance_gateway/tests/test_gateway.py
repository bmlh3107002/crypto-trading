"""BNG-01: ký HMAC, đồng hồ server, weight / 429 / 418, client chỉ đọc."""

from __future__ import annotations

import ast
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
import pytest

from binance_gateway import client as client_mod
from binance_gateway.client import READ_ONLY_PATHS, BinanceReadClient, klines_weight
from binance_gateway.clock import ServerClock
from binance_gateway.errors import (
    ClockNotSyncedError,
    ForbiddenEndpointError,
    GatewayError,
    IpBannedError,
    RateLimitedError,
)
from binance_gateway.ratelimit import UNKNOWN_LIMIT, RateGuard
from binance_gateway.signing import sign, signed_query

FIX = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 12, 15, 1, 0, 0, tzinfo=UTC)


def repr_short(v: bytes) -> str:
    return repr(v[:16])

# Ví dụ trong tài liệu chính thức (General Info, SIGNED Endpoint Examples — HMAC Keys).
DOC_SECRET = "2b5eb11e18796d12d88f13dc27dbbd02c2cc51ff7059765ed9821957d82bb4d9"
DOC_QUERY = ("symbol=BTCUSDT&side=BUY&type=LIMIT&quantity=1&price=9000&timeInForce=GTC"
             "&recvWindow=5000&timestamp=1591702613943")
DOC_SIG = "3c661234138461fcc7a7d8746c6558c9842d4e10870d2ecbedf7777cad694af9"


class Key:
    def __init__(self, v: str) -> None:
        self._v = v

    def reveal(self) -> str:
        return self._v


class Clock:
    def __init__(self, t: datetime = T0) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t


# --- ký ------------------------------------------------------------------------------------


def test_sign_matches_official_example():
    assert sign(DOC_QUERY, DOC_SECRET) == DOC_SIG


def test_signed_query_matches_official_example():
    q = signed_query(
        [("symbol", "BTCUSDT"), ("side", "BUY"), ("type", "LIMIT"), ("quantity", 1),
         ("price", 9000), ("timeInForce", "GTC")],
        timestamp_ms=1591702613943, secret=DOC_SECRET, recv_window_ms=5000)
    assert q == f"{DOC_QUERY}&signature={DOC_SIG}"
    assert q.endswith(f"&signature={DOC_SIG}")  # chữ ký đứng cuối


def test_signed_query_signs_exactly_what_is_sent():
    q = signed_query([("note", "a b&c=d")], timestamp_ms=1, secret="s" * 64)
    body, sig = q.rsplit("&signature=", 1)
    assert sign(body, "s" * 64) == sig
    assert dict(parse_qsl(body))["note"] == "a b&c=d"


@pytest.mark.parametrize("kw", [
    dict(timestamp_ms=0), dict(timestamp_ms=-1), dict(timestamp_ms=True), dict(timestamp_ms=1.5),
    dict(timestamp_ms=1, recv_window_ms=0), dict(timestamp_ms=1, recv_window_ms=60_001),
])
def test_signed_query_rejects_bad_args(kw):
    with pytest.raises(ValueError):
        signed_query([], secret="s" * 64, **kw)


@pytest.mark.parametrize("name", ["signature", "timestamp", "recvWindow"])
def test_signed_query_rejects_reserved_params(name):
    with pytest.raises(ValueError):
        signed_query([(name, "1")], timestamp_ms=1, secret="s" * 64)


def test_sign_requires_secret():
    with pytest.raises(ValueError):
        sign("a=1", "")


# --- đồng hồ server ------------------------------------------------------------------------


def ms(dt: datetime) -> int:
    return int((dt - datetime(1970, 1, 1, tzinfo=UTC)) / timedelta(milliseconds=1))


def test_clock_offset_uses_midpoint():
    c = Clock()
    sc = ServerClock(c)
    t1 = T0 + timedelta(milliseconds=200)
    # Server nhanh hơn máy 300 ms tại điểm giữa (T0 + 100 ms).
    s = sc.record(T0, ms(T0) + 100 + 300, t1)
    assert (s.offset_ms, s.rtt_ms) == (300, 200)
    c.t = t1
    assert sc.signing_allowed() and sc.timestamp_ms() == ms(t1) + 300


def test_clock_not_measured_blocks_signing():
    sc = ServerClock(Clock())
    assert sc.status() == "NOT_MEASURED"
    with pytest.raises(ClockNotSyncedError):
        sc.timestamp_ms()


def test_clock_skew_above_threshold_blocks():
    # 0-C18
    sc = ServerClock(Clock())
    sc.record(T0, ms(T0) + 1001, T0)
    assert sc.status() == "SKEW_TOO_HIGH"
    with pytest.raises(ClockNotSyncedError, match="SKEW"):
        sc.timestamp_ms()
    sc.record(T0, ms(T0) - 1000, T0)
    assert sc.status() == "OK"


@pytest.mark.parametrize("server,t1,err", [
    (None, T0, "BAD_SERVER_TIME"), ("1797318001860", T0, "BAD_SERVER_TIME"),
    (True, T0, "BAD_SERVER_TIME"), (0, T0, "BAD_SERVER_TIME"),
    (1797318001860, T0 - timedelta(milliseconds=1), "LOCAL_CLOCK_WENT_BACKWARDS"),
    (1797318001860, T0 + timedelta(milliseconds=2001), "RTT_TOO_HIGH"),
])
def test_bad_measurement_discards_previous_good_one(server, t1, err):
    sc = ServerClock(Clock())
    sc.record(T0, ms(T0), T0)
    assert sc.signing_allowed()
    sc.record(T0, server, t1)
    assert sc.status() == err and not sc.signing_allowed()


def test_clock_sample_goes_stale():
    c = Clock()
    sc = ServerClock(c)
    sc.record(T0, ms(T0), T0)
    c.t = T0 + timedelta(minutes=10, seconds=1)
    assert sc.status() == "STALE"


# --- weight / 429 / 418 --------------------------------------------------------------------


def test_unknown_limit_is_conservative_and_learned_from_exchange_info():
    g = RateGuard(Clock())
    assert g.limit_1m is None
    g.after_response(200, {"x-mbx-used-weight-1m": str(int(UNKNOWN_LIMIT * 0.8))})
    with pytest.raises(RateLimitedError, match="NEAR_WEIGHT_LIMIT"):
        g.before_request()
    for name in ("testnet", "mainnet"):
        data = json.loads((FIX / f"exchange_info_{name}_2026-12-15.json").read_text())
        g2 = RateGuard(Clock())
        g2.learn_limits(data["rateLimits"])
        assert g2.limit_1m == {"testnet": 6000, "mainnet": 2400}[name]


@pytest.mark.parametrize("bad", [None, {}, [{"rateLimitType": "REQUEST_WEIGHT"}],
                                 [{"rateLimitType": "REQUEST_WEIGHT", "interval": "MINUTE",
                                   "intervalNum": 1, "limit": "2400"}],
                                 [{"rateLimitType": "REQUEST_WEIGHT", "interval": "SECOND",
                                   "intervalNum": 10, "limit": 99999}],
                                 [{"rateLimitType": "REQUEST_WEIGHT", "interval": "MINUTE",
                                   "intervalNum": 1, "limit": True}]])
def test_learn_limits_ignores_garbage(bad):
    g = RateGuard(Clock())
    g.learn_limits(bad)
    assert g.limit_1m is None


def test_weight_threshold_and_minute_reset():
    c = Clock(T0 + timedelta(seconds=10))
    g = RateGuard(c)
    g.learn_limits([{"rateLimitType": "REQUEST_WEIGHT", "interval": "MINUTE",
                     "intervalNum": 1, "limit": 2400}])
    g.after_response(200, {"X-MBX-USED-WEIGHT-1M": "1919"})  # không phân biệt hoa thường
    g.before_request(1)  # 1920 ≤ 1920
    with pytest.raises(RateLimitedError):
        g.before_request(2)
    c.t = T0 + timedelta(minutes=1)  # phút mới → số đo cũ hết hiệu lực
    g.before_request(2)


def test_429_backs_off_with_retry_after_or_exponential():
    c = Clock()
    g = RateGuard(c)
    g.after_response(429, {"Retry-After": "7"})
    with pytest.raises(RateLimitedError, match="BACKING_OFF"):
        g.before_request()
    c.t = T0 + timedelta(seconds=7)
    g.before_request()
    g.after_response(429, {})  # lần 429 thứ hai liên tiếp → 120 s
    c.t += timedelta(seconds=119)
    with pytest.raises(RateLimitedError):
        g.before_request()
    c.t += timedelta(seconds=1)
    g.before_request()
    g.after_response(200, {})
    g.after_response(429, {"Retry-After": "abc"})  # sau 200 → đếm lại từ 60 s
    c.t += timedelta(seconds=60)
    g.before_request()


def test_limited_tells_a_lone_429_from_a_lasting_one():
    c = Clock()
    g = RateGuard(c)
    assert not g.limited and not g.answered
    g.after_response(429, {"Retry-After": "7"})
    assert g.limited and not g.answered
    c.t = T0 + timedelta(seconds=7)
    assert not g.limited  # lùi xong, chưa hỏi lại: chưa biết là kéo dài
    g.after_response(429, {"Retry-After": "7"})
    c.t += timedelta(hours=1)
    assert g.limited  # hỏi lại vẫn 429, từ đó chưa có câu trả lời tốt nào
    g.after_response(200, {})
    assert not g.limited and g.answered
    g.after_response(418, {})
    assert g.banned and not g.limited


def test_418_bans_forever_and_calls_on_ban():
    # 0-C20
    calls = []
    c = Clock()
    g = RateGuard(c, on_ban=lambda: calls.append(1))
    g.after_response(418, {"Retry-After": "120"})
    assert g.banned and calls == [1]
    c.t = T0 + timedelta(days=4)
    with pytest.raises(IpBannedError):
        g.before_request()
    g.after_response(200, {})
    assert g.banned


def says(at: datetime | str) -> str:
    """Nguyên văn mẫu -1003 trong tài liệu Futures; ``%s`` không ghi đơn vị."""
    v = at if isinstance(at, str) else ms(at)
    return (f"Way too many requests; IP banned until {v}. Please use the websocket for live "
            "updates to avoid bans.")


H = timedelta(hours=1)


@pytest.mark.parametrize("headers,message,end", [
    ({}, says(T0 + H), T0 + H),
    ({}, says(T0 + H).replace("IP banned", "IP(203.0.113.7) banned"), T0 + H),
    ({"retry-after": "120"}, "", T0 + timedelta(minutes=2)),
    ({"Retry-After": "120"}, says(T0 + H), T0 + H),  # hai nguồn khác nhau → lấy giờ muộn hơn
    ({"Retry-After": "7200"}, says(T0 + H), T0 + 2 * H),
    ({"Retry-After": "259200"}, says(T0 + timedelta(days=3)), T0 + timedelta(days=3)),
    # Không nói, hoặc nói không hiểu được → không biết. Không đoán đơn vị.
    ({}, "", None), ({}, "Way too many requests.", None),
    ({}, says(T0), None), ({}, says(T0 - H), None),  # đã qua
    ({}, says(T0 + timedelta(days=3, minutes=2)), None),  # quá 3 ngày: trái với tài liệu
    ({}, says(str(ms(T0 + H) // 1000)), None),  # 10 chữ số
    ({}, says(str(ms(T0 + H)) + "000"), None),  # 16 chữ số
    ({}, says("2026-12-15 02:00:00"), None), ({}, says("%s"), None),
    ({"Retry-After": "0"}, "", None), ({"Retry-After": "-5"}, "", None),
    ({"Retry-After": "259201"}, "", None), ({"Retry-After": "abc"}, says(T0 + H), T0 + H),
])
def test_ban_end_is_read_or_unknown(headers, message, end):
    g = RateGuard(Clock())
    g.after_response(418, headers, message)
    assert g.banned and g.banned_until == end


def test_ban_end_only_moves_later_and_never_lifts_the_ban():
    c = Clock()
    g = RateGuard(c)
    g.after_response(429, {"Retry-After": "60"}, says(T0 + H))
    assert not g.banned and g.banned_until is None  # 429 chưa phải là cấm
    g.after_response(418, {}, says(T0 + 2 * H))
    for headers, message in (({}, says(T0 + H)), ({}, ""), ({"Retry-After": "120"}, "")):
        g.after_response(418, headers, message)
        assert g.banned_until == T0 + 2 * H
    g.after_response(418, {}, says(T0 + 3 * H))
    assert g.banned_until == T0 + 3 * H
    c.t = T0 + 4 * H  # qua giờ rồi vẫn không tự gửi lại
    with pytest.raises(IpBannedError):
        g.before_request()


# --- client --------------------------------------------------------------------------------


def make(handler, base="https://fapi.binance.com", **kw):
    c = Clock()
    g = RateGuard(c, **kw)
    sc = ServerClock(c)
    cl = BinanceReadClient(base, guard=g, server_clock=sc, clock=c,
                           transport=httpx.MockTransport(handler))
    return cl, g, sc, c


def test_sync_time_and_exchange_info_against_real_shapes():
    ei = json.loads((FIX / "exchange_info_mainnet_2026-12-15.json").read_text())

    def h(req: httpx.Request):
        assert req.method == "GET" and "X-MBX-APIKEY" not in req.headers
        if req.url.path == "/fapi/v1/time":
            return httpx.Response(200, json={"serverTime": ms(T0)},
                                  headers={"x-mbx-used-weight-1m": "1"})
        return httpx.Response(200, json=ei, headers={"x-mbx-used-weight-1m": "2"})

    cl, g, sc, _ = make(h)
    assert cl.sync_time() == ms(T0) and sc.signing_allowed()
    info = cl.exchange_info()
    assert {s["symbol"] for s in info["symbols"]} == {"BTCUSDT", "ETHUSDT"}
    assert g.limit_1m == 2400 and g.used_1m == 2


def test_signed_request_has_key_header_and_valid_signature():
    seen = {}

    def h(req: httpx.Request):
        if req.url.path == "/fapi/v1/time":
            return httpx.Response(200, json={"serverTime": ms(T0)})
        seen["key"] = req.headers.get("X-MBX-APIKEY")
        seen["query"] = req.url.query.decode()
        return httpx.Response(200, json={"ipRestrict": True})

    cl, *_ = make(h, base="https://api.binance.com")
    cl.sync_time()
    out = cl.api_restrictions(Key("K" * 64), Key("S" * 64))
    assert out == {"ipRestrict": True} and seen["key"] == "K" * 64
    body, sig = seen["query"].rsplit("&signature=", 1)
    assert sign(body, "S" * 64) == sig
    assert dict(parse_qsl(body))["timestamp"] == str(ms(T0))


def test_signed_request_refused_without_clock_sync():
    sent = []
    cl, *_ = make(lambda req: sent.append(req) or httpx.Response(200, json={}))
    with pytest.raises(ClockNotSyncedError):
        cl.api_restrictions(Key("K" * 64), Key("S" * 64))
    assert sent == []  # không gửi gì


@pytest.mark.parametrize("status,body,code", [
    (401, {"code": -2015, "msg": "Invalid API-key, IP, or permissions for action."},
     "KEY_REJECTED"),
    (400, {"code": -1021, "msg": "x"}, "TIMESTAMP_OUT_OF_WINDOW"),
    (400, {"code": -1022, "msg": "x"}, "INVALID_SIGNATURE"),
    (400, {"code": -4000, "msg": "x"}, "BINANCE_-4000"),
    (400, {"code": "x"}, "HTTP_400"),
    (503, {"x": 1}, "HTTP_503"),
    (500, "not json", "BAD_JSON"),
])
def test_errors_mapped_to_short_codes(status, body, code):
    def h(req):
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    cl, *_ = make(h)
    with pytest.raises(GatewayError) as e:
        cl.exchange_info()
    assert e.value.code == code and str(e.value) == code


def test_429_then_requests_blocked_without_sending():
    sent = []

    def h(req):
        sent.append(req)
        return httpx.Response(429, json={"code": -1003}, headers={"Retry-After": "30"})

    cl, *_ = make(h)
    with pytest.raises(RateLimitedError):
        cl.exchange_info()
    with pytest.raises(RateLimitedError):
        cl.exchange_info()
    assert len(sent) == 1  # lần hai không được gửi (không spam sau 429)


def test_418_stops_everything():
    sent, banned = [], []

    def h(req):
        sent.append(req)
        return httpx.Response(418, json={"code": -1003})

    cl, g, *_ = make(h, on_ban=lambda: banned.append(1))
    with pytest.raises(IpBannedError):
        cl.exchange_info()
    with pytest.raises(IpBannedError):
        cl.sync_time()
    assert len(sent) == 1 and banned == [1]


def test_418_end_time_read_from_the_body_and_ip_never_logged(caplog):
    body = {"code": -1003, "msg": says(T0 + H).replace("IP banned", "IP(203.0.113.7) banned")}
    cl, g, *_ = make(lambda req: httpx.Response(418, json=body))
    with caplog.at_level("DEBUG"), pytest.raises(IpBannedError) as e:
        cl.exchange_info()
    assert g.banned_until == T0 + H
    assert "203.0.113.7" not in caplog.text + str(e.value) + repr(vars(g))


@pytest.mark.parametrize("body", [
    b"", b"<html>teapot</html>", b"\xff\xfe\x00", b"null", b"[]", b'"x"', b'{"msg": 5}',
    b'{"msg": null}', b"[" * 200_000], ids=repr_short)
def test_418_with_a_strange_body_still_bans(body):
    banned = []
    cl, g, *_ = make(lambda req: httpx.Response(418, content=body),
                     on_ban=lambda: banned.append(1))
    with pytest.raises(IpBannedError):
        cl.exchange_info()
    assert g.banned and g.banned_until is None and banned == [1]


@pytest.mark.parametrize("exc,code", [(httpx.ReadTimeout("t"), "TIMEOUT"),
                                      (httpx.ConnectError("c"), "NETWORK_ERROR")])
def test_network_errors_short_codes_and_clock_invalidated(exc, code):
    def h(req):
        raise exc

    cl, _, sc, _ = make(h)
    sc.record(T0, ms(T0), T0)
    with pytest.raises(GatewayError) as e:
        cl.sync_time()
    assert e.value.code == code and e.value.__cause__ is None
    assert not sc.signing_allowed()  # đo hỏng → không dùng tiếp số đo cũ


def test_redirect_not_followed():
    def h(req):
        return httpx.Response(302, headers={"Location": "https://evil.example/x"})

    cl, *_ = make(h)
    with pytest.raises(GatewayError, match="BAD_JSON|HTTP_302"):
        cl.exchange_info()


def test_non_https_base_rejected():
    with pytest.raises(ValueError):
        BinanceReadClient("http://fapi.binance.com", guard=RateGuard(Clock()),
                          server_clock=ServerClock(Clock()))


def test_unlisted_path_forbidden_before_sending():
    sent = []
    cl, *_ = make(lambda req: sent.append(req) or httpx.Response(200, json={}))
    for p in ("/fapi/v1/order", "/fapi/v1/leverage", "/fapi/v1/listenKey", "/fapi/v2/account"):
        with pytest.raises(ForbiddenEndpointError):
            cl._get(p)
    assert sent == []


# --- chỉ đọc (0-C27) -----------------------------------------------------------------------

SRC = Path(client_mod.__file__).parent
WRITE_ENDPOINT_WORDS = ("/order", "batchOrders", "/leverage", "marginType", "positionMargin",
                        "listenKey", "allOpenOrders", "countdownCancelAll", "positionSide/dual",
                        "/transfer", "withdraw")


def _code_strings(tree: ast.AST) -> list[str]:
    """Mọi chuỗi literal trong mã, trừ docstring (module / lớp / hàm)."""
    doc_ids = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = n.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                doc_ids.add(id(body[0].value))
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
            and isinstance(n.value, str) and id(n) not in doc_ids]


def test_source_contains_no_write_endpoints():
    for f in SRC.glob("*.py"):
        strings = _code_strings(ast.parse(f.read_text(encoding="utf-8")))
        for w in WRITE_ENDPOINT_WORDS:
            assert not any(w in s for s in strings), (f.name, w)


def test_scanner_would_catch_a_write_endpoint():
    # Tự kiểm bộ quét: thêm một endpoint ghi vào mã (không phải docstring) phải bị bắt.
    tree = ast.parse('"""Không có /fapi/v1/order ở đây."""\nP = {"/fapi/v1/order": 1}\n')
    strings = _code_strings(tree)
    assert "/fapi/v1/order" in strings
    assert not any("Không có" in s for s in strings)


def test_source_uses_only_get():
    for f in SRC.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and n.attr in {"post", "put", "delete", "patch",
                                                            "request", "stream", "send"}:
                pytest.fail(f"{f.name}: gọi HTTP .{n.attr} (GĐ0 chỉ GET)")


def test_allowed_paths_are_exactly_read_only():
    assert set(READ_ONLY_PATHS) == {"/fapi/v1/time", "/fapi/v1/exchangeInfo",
                                    "/sapi/v1/account/apiRestrictions", "/fapi/v1/klines",
                                    "/sapi/v1/system/status",
                                    "/fapi/v1/fundingRate", "/fapi/v1/fundingInfo",
                                    "/futures/data/openInterestHist",
                                    "/futures/data/globalLongShortAccountRatio",
                                    "/futures/data/topLongShortAccountRatio",
                                    "/futures/data/topLongShortPositionRatio",
                                    # Tài khoản (MAN-03): cả sáu đường đều chỉ có GET để xem.
                                    "/fapi/v3/account", "/fapi/v3/positionRisk",
                                    "/fapi/v1/accountConfig", "/fapi/v1/symbolConfig",
                                    "/fapi/v1/openOrders", "/fapi/v1/openAlgoOrders",
                                    # Funding dự kiến của một cặp, công khai (MAN-04).
                                    "/fapi/v1/premiumIndex",
                                    # Lịch sử số dư, chỉ GET (MAN-05).
                                    "/fapi/v1/income",
                                    # Từng lần khớp, SL / TP đã xong, chỉ GET (MAN-06).
                                    "/fapi/v1/userTrades", "/fapi/v1/allAlgoOrders"}


# --- tài khoản (MAN-03) --------------------------------------------------------------------------

K, S = Key("K" * 64), Key("S" * 64)
ACCOUNT_CALLS = [  # (tên hàm, tham số trước khóa, đường, kiểu trả về đúng)
    ("account", (), "/fapi/v3/account", {}),
    ("positions", (), "/fapi/v3/positionRisk", []),
    ("account_config", (), "/fapi/v1/accountConfig", {}),
    ("symbol_config", ("BTCUSDT",), "/fapi/v1/symbolConfig", []),
    ("open_orders", ("BTCUSDT",), "/fapi/v1/openOrders", []),
    ("open_algo_orders", ("BTCUSDT",), "/fapi/v1/openAlgoOrders", []),
]


def account_client(answer, status=200):
    seen = []

    def h(req: httpx.Request):
        if req.url.path == "/fapi/v1/time":
            return httpx.Response(200, json={"serverTime": ms(T0)})
        seen.append(req)
        return httpx.Response(status, json=answer)

    cl, g, *_ = make(h)
    cl.sync_time()
    return cl, g, seen


@pytest.mark.parametrize("name,args,path,good", ACCOUNT_CALLS)
def test_account_calls_are_signed_gets_for_one_symbol(name, args, path, good):
    cl, _, seen = account_client(good)
    assert getattr(cl, name)(*args, K, S) == good
    (req,) = seen
    assert (req.method, req.url.path, req.headers["X-MBX-APIKEY"]) == ("GET", path, "K" * 64)
    body, sig = req.url.query.decode().rsplit("&signature=", 1)
    assert sign(body, "S" * 64) == sig
    assert dict(parse_qsl(body)).get("symbol") == (args[0] if args else None)


@pytest.mark.parametrize("name,args,path,good", ACCOUNT_CALLS)
def test_account_answer_of_the_wrong_shape_is_an_error(name, args, path, good):
    cl, *_ = account_client([] if good == {} else {})
    with pytest.raises(GatewayError, match="BAD_ACCOUNT_DATA"):
        getattr(cl, name)(*args, K, S)


@pytest.mark.parametrize("symbol", ["BTCUSDT_260327", "币安人生USDT", "1000SHIBUSDT"])
def test_any_symbol_the_exchange_names_can_be_asked(symbol):
    cl, _, seen = account_client([])
    cl.open_algo_orders(symbol, K, S)
    assert dict(parse_qsl(seen[0].url.query.decode()))["symbol"] == symbol


@pytest.mark.parametrize("symbol", ["", "A", "BTC USDT", "BTCUSDT&side=BUY", "A=B", "../x", None,
                                    5])
def test_strange_symbol_sends_nothing(symbol):
    cl, _, seen = account_client([])
    for name in ("symbol_config", "open_orders", "open_algo_orders"):
        with pytest.raises(ValueError):
            getattr(cl, name)(symbol, K, S)
    assert seen == []


def test_premium_index_is_public_and_for_one_symbol():
    cl, _, seen = account_client({"symbol": "币安人生USDT"})
    assert cl.premium_index("币安人生USDT") == {"symbol": "币安人生USDT"}
    (req,) = seen
    assert (req.method, req.url.path) == ("GET", "/fapi/v1/premiumIndex")
    assert dict(parse_qsl(req.url.query.decode())) == {"symbol": "币安人生USDT"}
    assert "X-MBX-APIKEY" not in req.headers
    for bad in ("", None, "A=B", "BTCUSDT&x=1"):
        with pytest.raises(ValueError):
            cl.premium_index(bad)
    assert len(seen) == 1
    with pytest.raises(GatewayError, match="BAD_PREMIUM_INDEX"):
        account_client([])[0].premium_index("BTCUSDT")


@pytest.mark.parametrize("bcode", [-2008, -2014, -2015])
def test_rejected_key_has_one_code(bcode):
    cl, *_ = account_client({"code": bcode, "msg": "IP 1.2.3.4"}, status=401)
    with pytest.raises(GatewayError) as e:
        cl.account(K, S)
    assert (e.value.code, e.value.binance_code) == ("KEY_REJECTED", bcode)


def test_frequent_calls_log_only_failures(caplog):
    caplog.set_level("INFO", logger="binance_gateway")
    cl, *_ = account_client({})
    cl.account(K, S)
    assert "/fapi/v3/account" not in caplog.text
    cl, *_ = account_client({"code": -2015}, status=401)
    with pytest.raises(GatewayError):
        cl.account(K, S)
    assert "/fapi/v3/account 401" in caplog.text
    assert "KKKK" not in caplog.text and "signature" not in caplog.text


# --- nến (BNG-03) --------------------------------------------------------------------------------


def kline_client(handler):
    clock = Clock()
    return BinanceReadClient("https://fapi.binance.com", guard=RateGuard(clock),
                             server_clock=ServerClock(clock), clock=clock,
                             transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("limit,weight", [(1, 1), (99, 1), (100, 2), (499, 2), (500, 5),
                                          (1000, 5), (1001, 10), (1500, 10)])
def test_klines_weight(limit, weight):
    assert klines_weight(limit) == weight


def test_klines_request_public_and_raw():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json=[[1, "45005.50"]])
    assert kline_client(h).klines("BTCUSDT", "1h", start_ms=5, end_ms=9, limit=7) == [
        [1, "45005.50"]]
    (req,) = seen
    assert req.method == "GET" and req.url.path == "/fapi/v1/klines"
    assert dict(req.url.params) == {"symbol": "BTCUSDT", "interval": "1h", "startTime": "5",
                                    "endTime": "9", "limit": "7"}
    assert "x-mbx-apikey" not in req.headers


def test_klines_uses_real_weight_near_limit():
    # Còn chỗ cho weight 1 nhưng không đủ cho 10 → chỉ request nhỏ được gửi.
    c = kline_client(lambda r: httpx.Response(200, json=[]))
    c.guard.limit_1m, c.guard.used_1m, c.guard._used_at = 100, 75, T0
    c.klines("BTCUSDT", "1h", start_ms=0, end_ms=1, limit=10)
    with pytest.raises(RateLimitedError):
        c.klines("BTCUSDT", "1h", start_ms=0, end_ms=1, limit=1500)


@pytest.mark.parametrize("kw", [
    {"symbol": "btcusdt"}, {"symbol": "BTC&x=1"}, {"symbol": "BTCUSDT\n"}, {"interval": "1m"},
    {"start_ms": -1}, {"start_ms": 10, "end_ms": 9}, {"limit": 0}, {"limit": 1501},
    {"limit": True}, {"end_ms": 1.5}])
def test_klines_bad_args_send_nothing(kw):
    c = kline_client(lambda r: pytest.fail("không được gửi"))
    args = {"symbol": "BTCUSDT", "interval": "1h", "start_ms": 0, "end_ms": 9, "limit": 5} | kw
    with pytest.raises(ValueError):
        c.klines(args.pop("symbol"), args.pop("interval"), **args)


@pytest.mark.parametrize("body", [{}, None, "x", [[1], [2]]])
def test_klines_bad_body(body):
    c = kline_client(lambda r: httpx.Response(200, content=json.dumps(body)))
    with pytest.raises(GatewayError, match="BAD_KLINES"):
        c.klines("BTCUSDT", "1h", start_ms=0, end_ms=9, limit=1)


# --- funding, thống kê (ING-08, ING-09) ----------------------------------------------------------


def test_funding_and_stats_requests():
    seen = []

    def h(req):
        seen.append((req.url.path, dict(req.url.params)))
        return httpx.Response(200, json=[{"x": 1}])
    c = kline_client(h)
    assert c.funding_rates("BTCUSDT", start_ms=1, end_ms=2) == [{"x": 1}]
    c.funding_info()
    for kind in client_mod.FUTURES_STATS:
        c.futures_stats(kind, "ETHUSDT", start_ms=1, end_ms=2)
    rng = {"startTime": "1", "endTime": "2"}
    assert seen[0] == ("/fapi/v1/fundingRate", {"symbol": "BTCUSDT", "limit": "1000"} | rng)
    assert seen[1] == ("/fapi/v1/fundingInfo", {})
    assert [p for p, _ in seen[2:]] == [
        "/futures/data/openInterestHist", "/futures/data/globalLongShortAccountRatio",
        "/futures/data/topLongShortAccountRatio", "/futures/data/topLongShortPositionRatio"]
    assert all(q == {"symbol": "ETHUSDT", "period": "1h", "limit": "500"} | rng
               for _, q in seen[2:])


def test_funding_and_stats_bad_input_and_body():
    c = kline_client(lambda r: httpx.Response(200, json={"code": 1}))
    for call in (lambda: c.futures_stats("TAKER", "BTCUSDT", start_ms=1, end_ms=2),
                 lambda: c.futures_stats("OPEN_INTEREST", "BTC&a=1", start_ms=1, end_ms=2),
                 lambda: c.futures_stats("OPEN_INTEREST", "BTCUSDT", start_ms=1, end_ms=2,
                                         limit=501),
                 lambda: c.funding_rates("BTCUSDT", start_ms=3, end_ms=2)):
        with pytest.raises(ValueError):
            call()
    with pytest.raises(GatewayError, match="BAD_FUNDING$"):
        c.funding_rates("BTCUSDT", start_ms=1, end_ms=2)
    with pytest.raises(GatewayError, match="BAD_STATS"):
        c.futures_stats("TOP_ACCOUNT", "BTCUSDT", start_ms=1, end_ms=2)


# --- trạng thái hệ thống (ING-11) ----------------------------------------------------------------


@pytest.mark.parametrize("status,maintenance", [(0, False), (1, True)])
def test_system_status(status, maintenance):
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={"status": status, "msg": "x"})
    assert kline_client(h).system_maintenance() is maintenance
    assert seen[0].url.path == "/sapi/v1/system/status" and not seen[0].url.query
    assert "x-mbx-apikey" not in seen[0].headers


@pytest.mark.parametrize("body", [{}, [], {"status": 2}, {"status": "0"}, {"status": False},
                                  {"status": None}])
def test_system_status_unknown_value_is_an_error_not_normal(body):
    with pytest.raises(GatewayError, match="BAD_SYSTEM_STATUS"):
        kline_client(lambda r: httpx.Response(200, json=body)).system_maintenance()


# --- lịch sử số dư (MAN-05) ----------------------------------------------------------------------

def test_income_is_a_signed_get_with_an_explicit_range():
    row = {"incomeType": "COMMISSION"}
    cl, g, seen = account_client([row])
    assert cl.income(K, S, start_ms=5, end_ms=9) == [row]
    (req,) = seen
    q = req.url.params
    assert (req.method, req.url.path) == ("GET", "/fapi/v1/income")
    assert (q["startTime"], q["endTime"], q["limit"]) == ("5", "9", "1000")
    assert "signature" in q and "S" * 64 not in str(req.url)
    assert READ_ONLY_PATHS["/fapi/v1/income"] == 30
    assert cl.income(K, S, start_ms=0, end_ms=0, limit=1) == [row]


@pytest.mark.parametrize("over", [
    {"start_ms": -1}, {"start_ms": 10}, {"start_ms": 1.0}, {"start_ms": True}, {"end_ms": "9"},
    {"limit": 0}, {"limit": 1001}, {"limit": None}])
def test_income_refuses_a_bad_range_before_calling(over):
    cl, _, seen = account_client([])
    with pytest.raises(ValueError):
        cl.income(K, S, **{"start_ms": 5, "end_ms": 9} | over)
    assert not seen


@pytest.mark.parametrize("answer", [{}, {"rows": []}, "x", [{}] * 3])
def test_income_refuses_a_strange_answer(answer):
    cl, *_ = account_client(answer)
    with pytest.raises(GatewayError, match="BAD_ACCOUNT_DATA"):
        cl.income(K, S, start_ms=5, end_ms=9, limit=2)


def test_income_address_is_not_logged(caplog):
    """Log của gateway chỉ có đường, không có tham số và chữ ký. Log của httpx tắt khi chạy thật."""
    cl, *_ = account_client([])
    with caplog.at_level("DEBUG"):
        cl.income(K, S, start_ms=5, end_ms=9)
    said = [r.getMessage() for r in caplog.records if r.name == "binance_gateway"]
    assert said and not any("signature" in x or "startTime" in x or "K" * 64 in x for x in said)


# --- lịch sử lệnh (MAN-06) -----------------------------------------------------------------------

WEEK_MS = 7 * 24 * 3600 * 1000
HISTORY = [("user_trades", "/fapi/v1/userTrades"), ("all_algo_orders", "/fapi/v1/allAlgoOrders")]


@pytest.mark.parametrize("name, path", HISTORY)
def test_order_history_is_a_signed_get_for_one_pair(name, path):
    cl, _, seen = account_client([{"id": 1}])
    assert getattr(cl, name)("BTCUSDT", K, S, start_ms=5, end_ms=5 + WEEK_MS) == [{"id": 1}]
    (req,) = seen
    q = req.url.params
    assert (req.method, req.url.path) == ("GET", path) and READ_ONLY_PATHS[path] == 5
    assert (q["symbol"], q["startTime"], q["endTime"], q["limit"]) == (
        "BTCUSDT", "5", str(5 + WEEK_MS), "1000")
    assert "signature" in q and "S" * 64 not in str(req.url)
    assert getattr(cl, name)("BTCUSDT", K, S, start_ms=0, end_ms=0, limit=1) == [{"id": 1}]


@pytest.mark.parametrize("name, _", HISTORY)
@pytest.mark.parametrize("symbol, over", [
    ("BTCUSDT", {"start_ms": -1}), ("BTCUSDT", {"start_ms": 10}), ("BTCUSDT", {"start_ms": True}),
    ("BTCUSDT", {"end_ms": 9.0}), ("BTCUSDT", {"end_ms": 6 + WEEK_MS}), ("BTCUSDT", {"limit": 0}),
    ("BTCUSDT", {"limit": 1001}), ("BTC&x=1", {}), ("", {}), (None, {})])
def test_order_history_refuses_a_bad_question_before_calling(name, _, symbol, over):
    cl, _, seen = account_client([])
    with pytest.raises(ValueError):
        getattr(cl, name)(symbol, K, S, **{"start_ms": 5, "end_ms": 9} | over)
    assert not seen


@pytest.mark.parametrize("name, _", HISTORY)
@pytest.mark.parametrize("answer", [{}, "x", [{}] * 3])
def test_order_history_refuses_a_strange_answer(name, _, answer):
    cl, *_rest = account_client(answer)
    with pytest.raises(GatewayError, match="BAD_ACCOUNT_DATA"):
        getattr(cl, name)("BTCUSDT", K, S, start_ms=5, end_ms=9, limit=2)


def test_urgent_requests_use_the_reserved_part_but_not_more():
    clk = Clock()
    g = RateGuard(clk, threshold=0.8)
    g.learn_limits([{"rateLimitType": "REQUEST_WEIGHT", "interval": "MINUTE", "intervalNum": 1,
                     "limit": 100}])
    g.after_response(200, {"x-mbx-used-weight-1m": "90"})
    with pytest.raises(RateLimitedError):
        g.before_request(1)
    g.before_request(10, urgent=True)
    with pytest.raises(RateLimitedError):
        g.before_request(11, urgent=True)
    g.after_response(429, {})
    with pytest.raises(RateLimitedError, match="BACKING_OFF"):
        g.before_request(1, urgent=True)
    g.after_response(418, {})
    with pytest.raises(IpBannedError):
        g.before_request(1, urgent=True)


def test_timeout_can_be_shortened_for_the_order_side():
    import httpx

    from binance_gateway.client import DEFAULT_TIMEOUT, BinanceReadClient
    from binance_gateway.clock import ServerClock
    from binance_gateway.ratelimit import RateGuard

    def seen(**kw):
        got = []

        def h(req):
            got.append(req.extensions["timeout"])
            return httpx.Response(200, json={"serverTime": 1})
        now = lambda: datetime(2026, 12, 24, tzinfo=UTC)  # noqa: E731
        c = BinanceReadClient("https://demo-fapi.binance.com", guard=RateGuard(now), clock=now,
                              server_clock=ServerClock(now), transport=httpx.MockTransport(h), **kw)
        c.sync_time()
        return got[0]["read"]
    assert (seen(), seen(timeout=httpx.Timeout(3.0))) == (DEFAULT_TIMEOUT.read, 3.0)
