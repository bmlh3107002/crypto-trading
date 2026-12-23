"""NTF-09 / DEC-57: báo "vẫn còn sống" ra ngoài. Không gọi healthchecks.io thật."""

from __future__ import annotations

import io
import logging
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from crypto_trading.common.secrets import Secret
from crypto_trading.notify import heartbeat as hb
from crypto_trading.notify.heartbeat import BadUrl, Heartbeat, load_heartbeat, ping
from crypto_trading.ops.logging import configure_logging, redact

UUID = "0a1b2c3d-1111-4222-8333-abcdefabcdef"
HEART = f"https://hc-ping.com/{UUID}"


@contextmanager
def outside(status=200, body=b"OK", *, hang=False, drip=False):
    seen, gone = [], threading.Event()

    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen.append((self.path, dict(self.headers)))
            if hang:
                gone.wait(5)
                return
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/khac")
            self.end_headers()
            try:
                self.wfile.write(body)
                while drip and not gone.wait(0.03):
                    self.wfile.write(b" ")
                    self.wfile.flush()
            except OSError:
                pass

        def log_message(self, *_) -> None:
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield Secret("heartbeat_url", f"http://127.0.0.1:{s.server_port}/{UUID}"), seen
    finally:
        gone.set()
        s.shutdown()
        s.server_close()


# --- địa chỉ --------------------------------------------------------------------------------------

def test_address_from_env():
    assert load_heartbeat({}) is None and load_heartbeat({hb.URL_VAR: "  "}) is None
    assert load_heartbeat({hb.URL_VAR: f" {HEART}\n"}).reveal() == HEART


@pytest.mark.parametrize("raw", [
    "x", UUID, HEART.replace("https", "http"), HEART + "/fail", HEART + "?a=1", HEART[:-1],
    HEART.replace("hc-ping.com", "hc-ping.com.la.vn"), HEART.replace("hc-ping.com", "a@la.vn"),
    HEART.upper(), "https://hc-ping.com/khoa-bi-mat/ten"])
def test_anything_else_is_refused_without_repeating_it(raw):
    with pytest.raises(BadUrl) as e:
        load_heartbeat({hb.URL_VAR: raw})
    assert str(e.value) == hb.URL_VAR


def test_address_never_shows_in_logs():
    other = UUID.replace("0a1b", "9f8e")  # chưa test nào đăng ký
    load_heartbeat({hb.URL_VAR: f"https://hc-ping.com/{other}"})
    assert other not in redact(f"id={other}") and other not in redact(f"GET hc-ping.com/{other}")
    load_heartbeat({hb.URL_VAR: HEART})
    out = io.StringIO()
    configure_logging("DEBUG", out)
    with outside(status=404) as (url, _):
        Heartbeat(url).beat()
        logging.getLogger("la").warning("url %s", url.reveal())
    assert "NOT_FOUND" in out.getvalue() and UUID not in out.getvalue()


# --- một lần gọi ----------------------------------------------------------------------------------

@pytest.mark.parametrize("status,body,want", [
    (200, b"OK", None), (200, b"OK\n", None), (200, b"OK (not found)", "NOT_FOUND"),
    (200, b"OK (rate limited)", "RATE_LIMITED"),
    (200, b"<html>dang nhap wifi</html>", "BAD_RESPONSE"),
    (200, b"", "BAD_RESPONSE"), (200, b" " * 9000 + b"OK", "BAD_RESPONSE"), (404, b"", "NOT_FOUND"),
    (302, b"OK", "HTTP_UNEXPECTED"), (500, b"OK", "HTTP_500")])
def test_only_a_clear_ok_counts(status, body, want):
    with outside(status, body) as (url, seen):
        assert ping(url) == want
    assert [p for p, _ in seen] == [f"/{UUID}"]


def test_nothing_about_the_user_is_sent():
    with outside() as (url, seen):
        ping(url)
    [(_, headers)] = seen
    assert set(headers) == {"Host", "Accept", "Accept-Encoding", "Connection", "User-Agent"}
    assert headers["User-Agent"].startswith("python-httpx/")


def test_no_network_or_slow_answer_never_hangs():
    fast = {"timeout": httpx.Timeout(0.3), "max_time": 0.4}
    assert ping(Secret("heartbeat_url", f"http://127.0.0.1:1/{UUID}"), **fast) == "NETWORK_ERROR"
    for how, want in (({"hang": True}, "TIMEOUT"), ({"drip": True}, "BAD_RESPONSE")):
        with outside(**how) as (url, _):
            t = time.monotonic()
            assert ping(url, **fast) == want and time.monotonic() - t < 2


# --- nhịp gọi -------------------------------------------------------------------------------------

def test_every_five_minutes_and_sooner_after_a_failure(caplog):
    caplog.set_level(logging.INFO)
    now, calls, answers = [0.0], [], [None, None, "TIMEOUT", "TIMEOUT", None]

    def send(_):
        calls.append(now[0])
        return answers.pop(0) if answers else None
    heart = Heartbeat(Secret("heartbeat_url", HEART), send=send, mono=lambda: now[0])
    for _ in range(40):
        heart.beat()
        now[0] += 30
    assert calls == [0, 300, 600, 660, 720, 1020]
    # Chỉ ghi log khi đổi trạng thái: được, hỏng, được lại.
    assert [r.levelname for r in caplog.records] == ["INFO", "ERROR", "INFO"]


def test_five_minutes_fits_what_the_user_set_up():
    # Người dùng đặt Period 5 phút + Grace 10 phút: lỡ một, hai lần gọi thì chưa bị báo nhầm.
    assert hb.EVERY == 300 and hb.EVERY + 3 * (hb.RETRY + hb.MAX_TIME) < 15 * 60
