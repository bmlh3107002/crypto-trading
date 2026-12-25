"""ING-11: kênh thông báo của Binance, chỉ nhận. Có một lượt chạy với máy chủ WebSocket thật."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

import pytest
from websockets.exceptions import ConnectionClosedOK, InvalidStatus
from websockets.frames import Close
from websockets.sync.client import connect as real_connect
from websockets.sync.server import serve

from binance_gateway import announcements as mod
from binance_gateway.announcements import AnnouncementError, Heard, listen, parse, signed_url
from binance_gateway.clock import ServerClock
from binance_gateway.errors import ClockNotSyncedError, IpBannedError, RateLimitedError
from binance_gateway.ratelimit import RateGuard
from binance_gateway.signing import sign

BASE = "wss://api.binance.com"
T0 = datetime(2026, 12, 25, 1, tzinfo=UTC)
#: Ví dụ trong tài liệu, phần ``data`` là chuỗi JSON nằm trong JSON.
BODY = {"catalogId": 161, "catalogName": "Delisting", "publishDate": 1753257631403,
        "title": "Notice of...", "body": "This is...", "disclaimer": "Trade on-the-go..."}
CONFIRM = json.dumps({"type": "COMMAND", "data": "SUCCESS", "subType": "SUBSCRIBE",
                      "code": "00000000"})


def data(topic="com_announcement_en", **change):
    return json.dumps({"type": "DATA", "topic": topic, "data": json.dumps(BODY | change)})


class Key:
    def __init__(self, v):
        self.v = v

    def reveal(self):
        return self.v


KEY, SECRET = Key("K" * 64), Key("S" * 64)


def synced(offset_ms=0):
    c = ServerClock(lambda: T0)
    ms = int(T0.timestamp() * 1000)
    c.record(T0, ms + offset_ms, T0)
    return c


class Ws:
    """Kết nối giả. Kịch bản: (giây trôi qua, tin | None | Exception). ``alive``: có đáp PING."""

    def __init__(self, script=(), alive=True, refuse=None):
        self.script, self.alive, self.refuse = list(script), alive, refuse
        self.t, self.pings, self.calls = 0.0, [], []

    def connect(self, url, **kw):
        self.calls.append((url, kw))
        if self.refuse is not None:
            raise self.refuse
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ping(self, payload):
        self.pings.append((self.t, payload))
        e = threading.Event()
        if self.alive:
            e.set()
        return e

    def recv(self, timeout):
        dt, x = self.script.pop(0) if self.script else (timeout, None)
        self.t += dt
        if x is None:
            raise TimeoutError
        if isinstance(x, Exception):
            raise x
        return x


def run(ws, seconds=60.0, got=None, clock=None, guard=None, **kw):
    return listen(BASE, KEY, SECRET, clock=clock or synced(), guard=guard or RateGuard(lambda: T0),
                  seconds=seconds, on_news=([] if got is None else got).append,
                  connect=ws.connect, monotonic=lambda: ws.t, **kw)


# --- ký ------------------------------------------------------------------------------------------

def test_signature_matches_the_example_in_the_docs():
    payload = ("random=56724ac693184379ae23ffe5e910063c&topic=topic1&recvWindow=30000"
               "&timestamp=1753244327210")
    assert sign(payload, "Avqz4IQjoZSJOowMFSo3QZEd4ovfwLH7Kie8ZliTtP8ktDnqcX8bpCP7WluFtrfn") == \
        "8346d214e0da7165a0093043395f67e08c63f61b5d6e25779d513c11450e691b"


def test_url_is_sorted_so_both_readings_of_the_docs_agree():
    url = signed_url(BASE, "s" * 64, 1753244327210, "ab12")
    query = urlsplit(url).query
    head, _, signature = query.rpartition("&signature=")
    pairs = parse_qsl(head, strict_parsing=True)
    assert url.startswith("wss://api.binance.com/sapi/wss?")
    assert pairs == sorted(pairs) == [("random", "ab12"), ("recvWindow", "30000"),
                                      ("timestamp", "1753244327210"),
                                      ("topic", "com_announcement_en")]
    assert signature == hmac.new(b"s" * 64, head.encode(), hashlib.sha256).hexdigest()


def test_only_encrypted_connection():
    with pytest.raises(ValueError):
        signed_url("ws://api.binance.com", "s", 1, "a")


# --- đọc tin -------------------------------------------------------------------------------------

def test_documented_message():
    n = parse(json.loads(data()))
    assert (n.catalog_id, n.catalog, n.published_ms, n.title, n.body) == (
        161, "Delisting", 1753257631403, "Notice of...", "This is...")


@pytest.mark.parametrize("message", [
    {}, {"type": "DATA"}, {"type": "DATA", "topic": "com_announcement_en"},
    {"type": "DATA", "topic": "com_announcement_en", "data": "không phải json"},
    {"type": "DATA", "topic": "com_announcement_en", "data": BODY},
    {"type": "DATA", "topic": "com_announcement_en", "data": "[1]"},
    json.loads(data(topic="com_announcement_vi")), json.loads(data(title="  ")),
    json.loads(data(title=None)), json.loads(data(publishDate="1753257631403")),
    json.loads(data(publishDate=0)), json.loads(data(catalogId=True)),
    json.loads(data(catalogName=5)), json.loads(data(body=["x"])),
    json.loads(data()) | {"type": "COMMAND"}])
def test_unclear_message_is_not_guessed(message):
    assert parse(message) is None


def test_missing_body_is_allowed():
    assert parse(json.loads(data(body=None))).body == ""


# --- một kết nối ---------------------------------------------------------------------------------

def test_quiet_but_alive_connection():
    ws = Ws()
    assert run(ws, 60) == Heard(pongs=3)
    assert ws.pings == [(0.0, b""), (25.0, b""), (50.0, b"")]  # tài liệu: PING rỗng, dưới 30 giây
    [(url, kw)] = ws.calls
    assert kw["additional_headers"] == {"X-MBX-APIKEY": "K" * 64} and kw["ping_interval"] is None
    assert kw["max_size"] == 1 << 20  # một tin quá lớn thì ngắt, không nuốt hết bộ nhớ
    assert "K" * 64 not in url and "S" * 64 not in url and 60 <= ws.t <= 61


def test_beat_sees_the_state_and_can_stop():
    ws, seen = Ws([(1, CONFIRM), (1, data())]), []

    def beat(h):
        seen.append((h.pongs, h.confirmed, h.received))
        return len(seen) < 4
    h = run(ws, 60, beat=beat)
    assert seen == [(1, False, 0), (1, True, 0), (1, True, 1), (1, True, 1)]
    assert h == Heard(True, 1, 1) and ws.t == 3


def test_messages_are_told_apart():
    got = []
    h = run(Ws([(1, CONFIRM), (1, data(title="A")), (1, "rác"), (1, "[1]"), (1, data(title="B")),
                (0, b"\xff"), (0, data(title=""))]), 20, got)
    assert [n.title for n in got] == ["A", "B"]
    assert h.confirmed and h.received == 2 and len(h.other) == 4


def test_refused_subscription_is_not_a_confirmation():
    no = json.dumps({"type": "COMMAND", "data": "FAIL", "subType": "SUBSCRIBE", "code": "1"})
    h = run(Ws([(1, no)]), 5)
    assert not h.confirmed and h.other == (no,)


def test_unknown_messages_are_kept_short():
    h = run(Ws([(0, "x" * 900)] * 9), 5)
    assert len(h.other) == 5 and all(len(x) == 200 for x in h.other)


def test_silent_server_is_not_called_alive():
    ws = Ws(alive=False)
    with pytest.raises(AnnouncementError, match="^NO_PONG$"):
        run(ws, 60)
    assert ws.t < 30


def test_connection_lost():
    with pytest.raises(AnnouncementError, match="^ConnectionError$"):
        run(Ws([(1, ConnectionError("wss://…&signature=abc"))]))


def test_wrong_key_is_told_in_a_message_before_closing():
    """Gọi thật 2026-12-25 bằng khóa bịa: HTTP 101, một tin, rồi đóng với mã 1000 "Bye"."""
    said = '{"type":"COMMAND","data":"Invalid Api-Key ID.","subType":"REGISTER"}'
    bye = Close(1000, "Bye")
    with pytest.raises(AnnouncementError, match="^ConnectionClosedOK$") as e:
        run(Ws([(0, said), (0, ConnectionClosedOK(bye, bye, True))]))
    assert e.value.said == (said,)
    with pytest.raises(AnnouncementError, match="^NO_PONG$") as e:
        run(Ws([(0, said)], alive=False), 60)
    assert e.value.said == (said,)


def refused(code, body=b"", headers=None):
    return InvalidStatus(SimpleNamespace(status_code=code, body=body, headers=headers or {}))


@pytest.mark.parametrize("body,want", [
    (b"", "HTTP_400"), (b"<html>", "HTTP_400"), (b"[1]", "HTTP_400"), (None, "HTTP_400"),
    (b'{"code":"x"}', "HTTP_400"), (b'{"code":-2015,"msg":"Invalid API-key"}', "HTTP_400_-2015")])
def test_refusal_code(body, want):
    ws = Ws(refuse=refused(400, body))
    with pytest.raises(AnnouncementError) as e:
        run(ws)
    assert str(e.value) == want and e.value.__cause__ is None and len(ws.calls) == 1


def test_banned_or_told_to_slow_down():
    bans = []
    g = RateGuard(lambda: T0, on_ban=lambda: bans.append(1))
    with pytest.raises(AnnouncementError, match="^HTTP_418$"):
        run(Ws(refuse=refused(418)), guard=g)
    ws = Ws()
    with pytest.raises(IpBannedError):
        run(ws, guard=g)
    assert bans == [1] and ws.calls == []

    g = RateGuard(lambda: T0)
    with pytest.raises(AnnouncementError, match="^HTTP_429$"):
        run(Ws(refuse=refused(429, headers={"Retry-After": "60"})), guard=g)
    with pytest.raises(RateLimitedError):
        run(ws, guard=g)
    assert ws.calls == []


@pytest.mark.parametrize("clock", [ServerClock(lambda: T0), synced(5000)])
def test_no_signing_when_the_clock_is_wrong(clock):
    ws = Ws()
    with pytest.raises(ClockNotSyncedError):
        run(ws, clock=clock)
    assert ws.calls == []


def test_time_of_the_server_is_used():
    ws = Ws()
    run(ws, 1, clock=synced(700))
    assert f"&timestamp={int((T0 + timedelta(milliseconds=700)).timestamp() * 1000)}&" \
        in ws.calls[0][0]


def test_with_a_real_websocket_server(monkeypatch):
    """Đúng thư viện, đúng máy chủ: đường dẫn, header, PING / PONG thật."""
    monkeypatch.setattr(mod, "PING_EVERY", 0.2)
    monkeypatch.setattr(mod, "_POLL", 0.02)
    seen, got = [], []

    def handler(ws):
        seen.append((ws.request.path, ws.request.headers.get("X-MBX-APIKEY")))
        ws.send(CONFIRM)
        ws.send(data(title="Futures Maintenance"))
        for _ in ws:
            pass

    with serve(handler, "127.0.0.1", 0, ping_interval=None) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.socket.getsockname()[1]
        h = listen(BASE, KEY, SECRET, clock=synced(), guard=RateGuard(lambda: T0), seconds=0.7,
                   on_news=got.append, connect=lambda url, **k: real_connect(
                       url.replace(BASE, f"ws://127.0.0.1:{port}"), **k))
        srv.shutdown()
    [(path, key)] = seen
    assert path.startswith("/sapi/wss?random=") and key == "K" * 64
    assert h.confirmed and h.pongs >= 2 and h.received == 1 and h.other == ()
    assert got[0].title == "Futures Maintenance"
