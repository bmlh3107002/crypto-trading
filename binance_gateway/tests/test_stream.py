"""ING-05/07: luồng WebSocket chỉ nhận — im lặng, đứt, 24 giờ, 418/429, tin hỏng."""

from __future__ import annotations

import ast
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect as real_connect
from websockets.sync.server import serve

from binance_gateway import stream as mod
from binance_gateway.stream import MarketStream

A, B = "btcusdt@kline_1h", "btcusdt@markPrice@1s"
BASE = "wss://fstream.binance.com"


def msg(s, **d):
    return json.dumps({"stream": s, "data": d})


class Fake:
    """Kết nối giả: mỗi phần tử kịch bản = (giây trôi qua, tin | None | Exception)."""

    def __init__(self, *sessions):
        self.sessions, self.t, self.urls = list(sessions), 0.0, []

    def connect(self, url, **kw):
        assert kw["max_size"] and kw["open_timeout"]
        self.urls.append(url)
        s = self.sessions.pop(0)
        if isinstance(s, Exception):
            raise s
        return FakeWs(self, list(s))


class FakeWs:
    def __init__(self, fake, script):
        self.fake, self.script = fake, script

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def recv(self, timeout):
        if not self.script:
            raise ConnectionError("hết kịch bản")
        dt, x = self.script.pop(0)
        self.fake.t += dt
        if x is None:
            raise TimeoutError
        if isinstance(x, Exception):
            raise x
        return x


def make(fake, got=None, **kw):
    got = [] if got is None else got
    return MarketStream(BASE, "market", [A, B], lambda s, d: got.append((s, d)),
                        connect=fake.connect, monotonic=lambda: fake.t, **kw)


def status(code):
    return InvalidStatus(SimpleNamespace(status_code=code))


def test_routed_url_exact():
    f = Fake([])
    make(f).run_once()
    assert f.urls == [f"{BASE}/market/stream?streams={A}/{B}"]


@pytest.mark.parametrize("kw", [
    {"base_url": "ws://x"}, {"route": "private"}, {"route": ""}, {"streams": []},
    {"streams": ["btcusdt@bookTicker"]}, {"streams": ["listenKeyABC"]},
    {"streams": ["btcusdt@kline_1h&x=1"]}, {"streams": ["BTCUSDT@kline_1h"]}])
def test_bad_config_rejected(kw):
    a = {"base_url": BASE, "route": "market", "streams": [A]} | kw
    with pytest.raises(ValueError):
        MarketStream(a["base_url"], a["route"], a["streams"], lambda *x: None)


def test_messages_delivered_bad_ones_dropped():
    got = []
    f = Fake([(1, msg(A, x=1)), (0, "không phải json"), (0, "[]"), (0, msg("ethusdt@kline_1h")),
              (0, json.dumps({"stream": A, "data": [1]})), (1, msg(B, y=2))])
    make(f, got).run_once()
    assert got == [(A, {"x": 1}), (B, {"y": 2})]


def test_one_silent_stream_forces_reconnect():
    # Đường dẫn sai: A vẫn chảy, B không bao giờ tới → không được coi là khỏe.
    f = Fake([(1, msg(A))] * 100)
    s = make(f, silent_after=30)
    assert s.run_once() == 1.0
    assert s.state.error == "STREAM_SILENT" and not s.state.connected and 30 < f.t <= 32


def test_stream_of_only_broken_messages_counts_as_silent():
    def boom(s, d):
        if s == B:
            raise ValueError("hỏng")
    f = Fake([(0.5, msg(A)), (0.5, msg(B))] * 100)
    s = MarketStream(BASE, "market", [A, B], boom, connect=f.connect, monotonic=lambda: f.t)
    s.run_once()
    assert s.state.error == "STREAM_SILENT"


def test_backoff_doubles_caps_and_resets_only_after_stable():
    f = Fake(*[ConnectionError("x")] * 8)
    s = make(f)
    assert [s.run_once() for _ in range(8)] == [1, 2, 4, 8, 16, 32, 60, 60]
    f.sessions = [[(5, msg(A)), (0, msg(B)), (0, ConnectionError())]]  # sống 5 s rồi đứt
    assert s.run_once() == 60 and s.state.error == "ConnectionError"
    f.sessions = [[(20, msg(A)), (0, msg(B))] * 4 + [(0, ConnectionError())]]  # ổn 80 s
    assert s.run_once() == 1


def test_error_clears_only_when_every_stream_flows_again():
    seen = []
    f = Fake(ConnectionError(), [(1, msg(A)), (1, msg(A)), (1, msg(B)), (0, ConnectionError())])
    s = make(f)
    s._on_message = lambda st, d: seen.append(s.state.error)
    s.run_once()
    s.run_once()
    assert seen == ["ConnectionError"] * 3  # tới khi B có tin mới hết lỗi (kiểm ở dưới)
    f.sessions = [[(1, msg(A)), (1, msg(B)), (1, msg(A)), (0, ConnectionError())]]
    seen.clear()
    s.run_once()
    assert seen == ["ConnectionError", "ConnectionError", None]


def test_max_age_reconnects_at_once():
    f = Fake(ConnectionError(), [(20, msg(A)), (0, msg(B))] * 10)
    s = make(f, max_age=100)
    s.run_once()
    assert s.state.error == "ConnectionError"
    assert s.run_once() == 0.0  # thay kết nối trước 24 giờ: không chờ, không phải lỗi
    assert s.state.error is None and s._failures == 0
    assert mod.MAX_AGE < 24 * 3600


def test_418_stops_forever_and_calls_on_ban():
    bans, f = [], Fake(status(418))
    s = make(f, on_ban=lambda: bans.append(1))
    s.start()
    s._thread.join(2)
    assert bans == [1] and s.state.banned and s.state.error == "IP_BANNED" and len(f.urls) == 1


def test_429_long_backoff_other_status_normal():
    s = make(Fake(status(429), status(503)))
    assert s.run_once() == 900 and s.state.error == "HTTP_429"
    assert s.run_once() == 2 and s.state.error == "HTTP_503" and not s.state.banned


def test_never_sends_anything():
    # Chỉ nhận: mã nguồn không gọi .send / .ping / .pong.
    tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
    assert not [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                and n.attr in {"send", "ping", "pong"}]


def test_real_server_reconnects_after_cut(monkeypatch):
    # Thư viện thật + server thật trên máy: nhận tin, server cắt, tự nối lại, dừng gọn.
    monkeypatch.setattr(mod, "BASE_BACKOFF", 0.05)
    paths, got, enough = [], [], threading.Event()

    def handler(ws):
        paths.append(ws.request.path)
        ws.send(msg(A, n=len(paths)))
        ws.send(msg(B, n=len(paths)))  # rồi thoát → server đóng kết nối

    def on(s, d):
        got.append((s, d["n"]))
        if len(got) >= 6:
            enough.set()
    with serve(handler, "127.0.0.1", 0) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.socket.getsockname()[1]
        s = MarketStream(BASE, "market", [A, B], on, connect=lambda url, **k: real_connect(
            url.replace(BASE, f"ws://127.0.0.1:{port}"), **k))
        s.start()
        assert enough.wait(5)
        t = time.monotonic()
        s.stop()
        assert not s._thread.is_alive() and time.monotonic() - t < 3
        srv.shutdown()
    assert paths[0] == f"/market/stream?streams={A}/{B}" and s.state.connects >= 3
    assert got[:4] == [(A, 1), (B, 1), (A, 2), (B, 2)]
