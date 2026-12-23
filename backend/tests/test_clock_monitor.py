"""OPS-07: theo dõi đồng hồ máy + lệch giờ với server Binance (case 0-C17, 0-C18, 0-C20)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from binance_gateway.client import BinanceReadClient
from binance_gateway.clock import ServerClock
from binance_gateway.errors import IpBannedError
from binance_gateway.ratelimit import RateGuard
from fastapi.testclient import TestClient

from crypto_trading.api.app import create_app
from crypto_trading.api.main import binance_time_client, build_monitors
from crypto_trading.common.enums import BinanceEnv, SafetyState
from crypto_trading.config.auth import PASSWORD_HASH_VAR, PUBLIC_URL_VAR, load_auth_config
from crypto_trading.ops.clock import (
    DEFAULT_MAX_SKEW_MS,
    SKEW_VAR,
    ClockConfigError,
    ClockMonitor,
    classify_host,
    load_max_server_skew,
    measure_host_offset,
)
from crypto_trading.ops.key_monitor import binance_guard, binance_key_check
from crypto_trading.safety.supervisor import SafetySupervisor
from tests.test_api_key_check import GOOD, T0, ms
from tests.test_auth import HASH, PASSWORD, URL
from tests.test_key_monitor import mainnet_env

FAPI = "https://fapi.binance.com"


class Tick:
    """Đồng hồ giả, chỉ tiến khi test đẩy (``slow`` hoặc gán ``now``)."""

    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def safety(sqlite_file_repo):
    return SafetySupervisor(sqlite_file_repo, "safety-1")


def fapi_client(handler, clock, *, guard=None, max_skew_ms=DEFAULT_MAX_SKEW_MS, calls=None):
    def h(req: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(req.url.path)
        return handler(req)
    return BinanceReadClient(FAPI, guard=guard or RateGuard(clock), clock=clock,
                             server_clock=ServerClock(
                                 clock, max_skew=timedelta(milliseconds=max_skew_ms)),
                             transport=httpx.MockTransport(h))


def slow(handler, clock: Tick, delay: timedelta):
    """Request mất ``delay`` (đồng hồ giả chỉ tiến khi server "xử lý" — tính tay được)."""
    def h(req):
        clock.now += delay
        return handler(req)
    return h


def server_at(offset_ms: int):
    """Server Binance có giờ = T0 + offset (giờ máy giả luôn bắt đầu từ T0)."""
    return lambda req: httpx.Response(200, json={"serverTime": ms(T0) + offset_ms})


def no_host(monitor_kwargs=None):
    """Đồng hồ máy: không nguồn nào trả lời (để test phần Binance riêng)."""
    t = httpx.MockTransport(lambda req: httpx.Response(200))
    return {"host_client": httpx.Client(transport=t), **(monitor_kwargs or {})}


# --- cấu hình ngưỡng -----------------------------------------------------------------------------


def test_skew_default_and_tighten_only():
    assert load_max_server_skew({}) == timedelta(milliseconds=1000)
    assert load_max_server_skew({SKEW_VAR: ""}) == timedelta(milliseconds=1000)
    assert load_max_server_skew({SKEW_VAR: "500"}) == timedelta(milliseconds=500)
    assert load_max_server_skew({SKEW_VAR: "100"}) == timedelta(milliseconds=100)


@pytest.mark.parametrize("raw", ["1001", "5000", "99", "0", "-1", "abc", "1e3", " 500", "500 ",
                                 "5.5", "٥٠٠", "+500"])
def test_skew_rejects_bad_or_loosened(raw):
    with pytest.raises(ClockConfigError):
        load_max_server_skew({SKEW_VAR: raw})


# --- đồng hồ máy ---------------------------------------------------------------------------------


def test_classify_host():
    assert classify_host(None) == "UNKNOWN"
    assert classify_host(0.0) == "OK"
    assert classify_host(2.0) == "OK"
    assert classify_host(-2.0) == "OK"
    assert classify_host(2.01) == "WARN"
    assert classify_host(-30.0) == "WARN"


def host_transport(dates: dict[str, object]):
    def handler(req: httpx.Request) -> httpx.Response:
        d = dates.get(req.url.host)
        if isinstance(d, Exception):
            raise d
        if d is None:
            return httpx.Response(200)
        return httpx.Response(200, headers={"date": d})
    return httpx.Client(transport=httpx.MockTransport(handler))


SRC = tuple(f"https://s{i}.example/" for i in range(5))


def httpdate(dt: datetime) -> str:
    return format_datetime(dt, usegmt=True)


def test_host_offset_median_hand_computed():
    # Giờ máy cố định = T0 + 10 s. Date của server = T0 (cắt xuống tới giây → +0,5 s).
    # Lệch mỗi nguồn = 10 − 0,5 = 9,5 s; một nguồn sai hẳn (T0 − 1 giờ) không kéo trung vị.
    now = (T0 + timedelta(seconds=10)).timestamp()
    dates = {f"s{i}.example": httpdate(T0) for i in range(4)}
    dates["s4.example"] = httpdate(T0 - timedelta(hours=1))
    offset, n = measure_host_offset(host_transport(dates), SRC, now=lambda: now)
    assert n == 5 and offset == pytest.approx(9.5)
    assert classify_host(offset) == "WARN"


def test_host_needs_three_sources():
    now = T0.timestamp()
    dates = {"s0.example": httpdate(T0), "s1.example": httpdate(T0),
             "s2.example": httpx.ConnectError("x"), "s3.example": "không phải ngày",
             "s4.example": None}
    offset, n = measure_host_offset(host_transport(dates), SRC, now=lambda: now)
    assert (offset, n) == (None, 2)  # 0-C17: không đo được → UNKNOWN, không coi là OK
    assert classify_host(offset) == "UNKNOWN"


def test_host_slow_or_backwards_samples_dropped():
    seq = iter([0.0, 6.0,   # chậm > 5 s
                10.0, 9.0,  # giờ máy nhảy lùi
                20.0, 20.0, 30.0, 30.0, 40.0, 40.0])
    base = T0.timestamp()
    dates = {f"s{i}.example": httpdate(T0) for i in range(5)}
    offset, n = measure_host_offset(host_transport(dates), SRC, now=lambda: base + next(seq))
    assert n == 3
    assert offset == pytest.approx(30.0 - 0.5)  # trung vị của 19,5 / 29,5 / 39,5


# --- lệch với server Binance --------------------------------------------------------------------


def test_initial_snapshot_not_measured_signing_off():
    m = ClockMonitor(fapi_client(server_at(0), Tick()), **no_host())
    s = m.snapshot
    assert s.binance_state == "NOT_MEASURED" and not s.signing_allowed
    assert s.host_state == "UNKNOWN" and s.binance_offset_ms is None


def test_binance_ok_hand_computed():
    # t0 = T0, t1 = T0 + 100 ms → điểm giữa T0 + 50 ms; server = T0 + 250 → lệch 200 ms.
    clock = Tick()
    m = ClockMonitor(fapi_client(slow(server_at(250), clock, timedelta(milliseconds=100)), clock),
                     clock=clock, **no_host())
    s = m.check()
    assert (s.binance_state, s.binance_offset_ms, s.binance_rtt_ms) == ("OK", 200, 100)
    assert s.signing_allowed and s.max_server_skew_ms == 1000


@pytest.mark.parametrize("offset,limit,state", [
    (1000, 1000, "OK"), (1001, 1000, "SKEW_TOO_HIGH"), (-1001, 1000, "SKEW_TOO_HIGH"),
    (501, 500, "SKEW_TOO_HIGH"), (500, 500, "OK"),
])
def test_binance_skew_threshold(offset, limit, state):
    clock = Tick()
    m = ClockMonitor(fapi_client(server_at(offset), clock, max_skew_ms=limit), clock=clock,
                     **no_host())
    s = m.check()
    assert s.binance_state == state and s.signing_allowed is (state == "OK")
    assert s.binance_offset_ms == offset  # vẫn hiện số đo để người dùng biết lệch bao nhiêu


def test_rtt_too_high_not_trusted():
    clock = Tick()
    m = ClockMonitor(fapi_client(slow(server_at(0), clock, timedelta(milliseconds=2001)), clock),
                     clock=clock, **no_host())
    s = m.check()
    assert s.binance_state == "RTT_TOO_HIGH" and not s.signing_allowed
    assert s.binance_offset_ms is None


def test_bad_server_time():
    clock = Tick()
    for body in ({"serverTime": "123"}, {"serverTime": True}, {"serverTime": -5}, {}, []):
        m = ClockMonitor(fapi_client(lambda req, b=body: httpx.Response(200, json=b), clock),
                         clock=clock, **no_host())
        assert m.check().binance_state == "BAD_SERVER_TIME"


def test_stale_after_ten_minutes_even_if_thread_dead():
    clock = Tick()
    m = ClockMonitor(fapi_client(server_at(0), clock), clock=clock, **no_host())
    assert m.check().binance_state == "OK"
    clock.now += timedelta(minutes=10, seconds=1)
    s = m.snapshot  # không đo lại
    assert s.binance_state == "STALE" and not s.signing_allowed


def test_unreachable_clears_old_sample_then_recovers():
    clock = Tick()
    state = {"down": False}

    def handler(req):
        return httpx.Response(503, text="x") if state["down"] else server_at(0)(req)

    m = ClockMonitor(fapi_client(handler, clock), clock=clock, **no_host())
    assert m.check().signing_allowed
    state["down"] = True
    s = m.check()
    assert s.binance_state == "UNREACHABLE" and s.binance_offset_ms is None
    assert not s.signing_allowed  # không dùng tiếp số đo cũ
    state["down"] = False
    assert m.check().binance_state == "OK"


def test_network_error_unreachable():
    clock = Tick()

    def handler(req):
        raise httpx.ConnectError("boom")

    m = ClockMonitor(fapi_client(handler, clock), clock=clock, **no_host())
    assert m.check().binance_state == "UNREACHABLE"


def test_429_rate_limited_and_backs_off():
    clock = Tick()
    calls: list[str] = []
    m = ClockMonitor(fapi_client(lambda r: httpx.Response(429, headers={"Retry-After": "120"}),
                                 clock, calls=calls), clock=clock, **no_host())
    assert m.check().binance_state == "RATE_LIMITED"
    assert m.check().binance_state == "RATE_LIMITED"
    assert calls == ["/fapi/v1/time"]  # lần 2 không gửi (đang lùi lại)


def test_418_halts_and_stops_sending(safety):
    # 0-C20: 418 khi đo giờ → HALT; sau đó không gửi thêm request nào.
    clock = Tick()
    calls: list[str] = []
    guard = binance_guard(safety, clock)
    m = ClockMonitor(fapi_client(lambda r: httpx.Response(418, json={"code": -1003}), clock,
                                 guard=guard, calls=calls), clock=clock, **no_host())
    assert m.check().binance_state == "IP_BANNED"
    assert safety.state is SafetyState.HALTED and safety.last().reason_code == "IP_BANNED"
    assert m.check().binance_state == "IP_BANNED"
    assert calls == ["/fapi/v1/time"]


def test_ban_seen_by_key_check_stops_clock_requests(safety):
    # Guard dùng chung: 418 ở kiểm khóa → đồng hồ không gửi request nào tới host đó nữa.
    clock = Tick()
    guard = binance_guard(safety, clock)
    banned = httpx.MockTransport(lambda r: httpx.Response(418, json={"code": -1003}))
    run = binance_key_check(mainnet_env(), BinanceEnv.MAINNET, safety, transport=banned,
                            clock=clock, fapi_guard=guard)
    assert run().reasons == ("IP_BANNED",)
    calls: list[str] = []
    m = ClockMonitor(fapi_client(server_at(0), clock, guard=guard, calls=calls), clock=clock,
                     **no_host())
    assert m.check().binance_state == "IP_BANNED"
    assert calls == []


def test_no_fapi_client_not_measured():
    s = ClockMonitor(None, **no_host()).check()
    assert s.binance_state == "NOT_MEASURED" and not s.signing_allowed


def test_unexpected_error_does_not_kill_loop(caplog):
    clock = Tick()
    m = ClockMonitor(fapi_client(server_at(0), clock), clock=clock, **no_host())

    def boom():
        raise RuntimeError("host lỗi https://x/?signature=abc")
    m.check_host = boom  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR):
        s = m.check()
    assert s.binance_state == "OK"  # phần Binance vẫn đo
    assert all("signature=abc" not in r.getMessage() for r in caplog.records)


def test_unexpected_binance_error_is_not_ok():
    clock = Tick()
    m = ClockMonitor(fapi_client(server_at(0), clock), clock=clock, **no_host())
    m.check()

    def boom():
        raise RuntimeError("x")
    m.check_binance = boom  # type: ignore[method-assign]
    assert m.check().binance_state == "UNREACHABLE"


def test_host_and_binance_together():
    clock = Tick()
    now = T0.timestamp()
    dates = {f"s{i}.example": httpdate(T0) for i in range(5)}
    m = ClockMonitor(fapi_client(server_at(0), clock), clock=clock,
                     host_client=host_transport(dates), host_sources=SRC, now=lambda: now)
    s = m.check()
    assert (s.host_state, s.host_offset_s, s.host_sources) == ("OK", -0.5, 5)
    assert s.host_measured_at == T0 and s.binance_state == "OK"


def test_thread_start_stop():
    clock = Tick()
    m = ClockMonitor(fapi_client(server_at(0), clock), clock=clock, **no_host())
    m.start()
    m.stop(timeout=5)
    assert m._thread is None


# --- nối vào backend -----------------------------------------------------------------------------


def test_time_client_uses_env_host():
    guard = RateGuard(Tick())
    assert binance_time_client(BinanceEnv.TESTNET, guard, timedelta(seconds=1)).base_url \
        == "https://demo-fapi.binance.com"
    c = binance_time_client(BinanceEnv.MAINNET, guard, timedelta(milliseconds=300))
    assert c.base_url == FAPI and c.server_clock.max_skew == timedelta(milliseconds=300)
    assert c.guard is guard


def test_status_shows_clock(sqlite_file_repo):
    clock = Tick()
    m = ClockMonitor(fapi_client(server_at(1500), clock), clock=clock, **no_host())
    m.check()
    m.start = lambda: None  # type: ignore[method-assign]
    m.stop = lambda timeout=5: None  # type: ignore[method-assign]
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET", clock_monitor=m)
    with TestClient(app, base_url=URL, headers={"Origin": URL}) as c:
        c.post("/api/auth/login", json={"password": PASSWORD})
        s = c.get("/api/status").json()["clock"]
    assert s["binance_state"] == "SKEW_TOO_HIGH" and s["binance_offset_ms"] == 1500
    assert s["binance_signing_allowed"] is False and s["host_state"] == "UNKNOWN"
    assert s["max_server_skew_ms"] == 1000
    assert GOOD  # (dùng chung fixture dữ liệu với test kiểm khóa)


def _guard(until: datetime | None | str) -> RateGuard:
    g = RateGuard(lambda: T0)
    if until != "không cấm":
        g.after_response(418, {}, "" if until is None else f"IP banned until {ms(until)}.")
    return g


H = timedelta(hours=1)


@pytest.mark.parametrize("states,shown", [
    ([], None), (["không cấm", "không cấm"], None),
    (["không cấm", T0 + H], {"until": "2026-12-15T02:00:00Z"}),
    ([T0 + 2 * H, T0 + H], {"until": "2026-12-15T03:00:00Z"}),  # nhiều máy chủ: giờ muộn nhất
    ([None], {"until": None}),
    ([T0 + H, None], {"until": None}),  # còn một nơi chưa biết thì không nói giờ
])
def test_status_shows_ban_end(sqlite_file_repo, states, shown):  # 0-C20
    assert T0 == datetime(2026, 12, 15, 1, tzinfo=T0.tzinfo)
    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET",
                     guards=[_guard(x) for x in states])
    c = TestClient(app, base_url=URL, headers={"Origin": URL})
    assert c.get("/api/status").status_code == 401  # chưa đăng nhập thì không thấy
    c.post("/api/auth/login", json={"password": PASSWORD})
    assert c.get("/api/status").json()["ip_ban"] == shown


def test_ban_end_goes_from_binance_reply_to_monitors_guards(safety):
    # 0-C20: phản hồi 418 thật (qua client) → đúng guard mà trang Tổng quan đọc.
    m = build_monitors(mainnet_env(), BinanceEnv.MAINNET, safety, timedelta(milliseconds=500),
                       safety._repo)
    try:
        src = m.rules._sources[BinanceEnv.MAINNET]
        until = datetime.now(T0.tzinfo).replace(microsecond=0) + H
        src._http = httpx.Client(base_url=FAPI, transport=httpx.MockTransport(
            lambda r: httpx.Response(418, json={
                "code": -1003, "msg": f"Way too many requests; IP banned until {ms(until)}."})))
        with pytest.raises(IpBannedError):
            src.exchange_info()
        assert [g.banned_until for g in m.guards if g.banned] == [until]
        assert safety.last().reason_code == "IP_BANNED"
    finally:
        m.clock.stop()


def test_monitors_share_guard_ban_blocks_key_check(safety):
    # 418 nhận ở đồng hồ → kiểm khóa (cùng host fapi) KHÔNG gửi request nào, báo IP_BANNED.
    m = build_monitors(mainnet_env(), BinanceEnv.MAINNET, safety, timedelta(milliseconds=500),
                       safety._repo)
    key_monitor, clock_monitor, feed = m.key, m.clock, m.candles
    assert m.rules._sources[BinanceEnv.MAINNET].guard is clock_monitor._fapi.guard
    try:
        clock_monitor._fapi.guard.after_response(418, {})
        assert safety.state is SafetyState.HALTED
        r = key_monitor.check_once()  # guard đã cấm → không chạm mạng
        assert r.reasons == ("IP_BANNED",)
        assert clock_monitor.check().binance_state == "IP_BANNED"
        assert feed._source.guard is clock_monitor._fapi.guard  # cùng host → cùng guard
        assert clock_monitor._fapi.server_clock.max_skew == timedelta(milliseconds=500)
    finally:
        clock_monitor.stop()


def test_lifespan_starts_and_stops_clock_monitor(sqlite_file_repo):
    events: list[str] = []

    class Fake:
        snapshot = ClockMonitor(None).snapshot

        def start(self):
            events.append("start")

        def stop(self, timeout=5.0):
            events.append("stop")

    cfg = load_auth_config({PUBLIC_URL_VAR: URL, PASSWORD_HASH_VAR: HASH})
    app = create_app(sqlite_file_repo, cfg, binance_env="TESTNET", clock_monitor=Fake())
    with TestClient(app, base_url=URL):
        assert events == ["start"]
    assert events == ["start", "stop"]
