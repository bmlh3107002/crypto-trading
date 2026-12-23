"""Máy chủ Telegram giả cho test: nhận tin, ghi lại, trả lời theo kịch bản. Không bao giờ gọi
Telegram thật."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "1234567890:AAFakeFakeFakeFakeFakeFakeFakeFake_-0"
CHAT = "987654321"


class FakeTelegram:
    """``script``: cách trả lời các request tiếp theo; hết kịch bản thì trả lời đúng. ``got``: nội
    dung các tin máy chủ **đã nhận**, kể cả khi trả lời hỏng."""

    def __init__(self) -> None:
        self.script: list = []
        self.got: list[dict] = []
        self.paths: list[str] = []
        self.url = ""
        self.release = threading.Event()
        #: Tin người dùng gửi cho bot, cho ``ct-telegram chat-id``.
        self.updates: list[dict] = []

    @property
    def texts(self) -> list[str]:
        return [g["text"] for g in self.got]

    def handle(self, h: BaseHTTPRequestHandler) -> None:
        body = json.loads(h.rfile.read(int(h.headers["Content-Length"])))
        self.got.append(body)
        self.paths.append(h.path)
        step = self.script.pop(0) if self.script else "ok"
        if step == "ok" and h.path.endswith("/getMe"):
            step = {"status": 200, "json": {"ok": True, "result": {"username": "thu_bot"}}}
        elif step == "ok" and h.path.endswith("/getUpdates"):
            new = [u for u in self.updates if u["update_id"] >= body.get("offset", 0)]
            if not new:
                self.release.wait(0.02)
            step = {"status": 200, "json": {"ok": True, "result": new[:100]}}
        if step == "hang":  # đã nhận tin nhưng không trả lời
            self.release.wait(5)
            return
        if step == "cut":
            h.connection.close()
            return
        if step == "drip":
            h.send_response(200)
            h.end_headers()
            for _ in range(200):
                if self.release.wait(0.05):
                    return
                h.wfile.write(b" ")
                h.wfile.flush()
            return
        status, data, headers = 200, None, {}
        if step == "ok":
            data = {"ok": True, "result": {"message_id": len(self.got),
                                           "chat": {"id": int(CHAT), "type": "private"}}}
        elif isinstance(step, dict):
            status, data = step["status"], step.get("json")
            headers = step.get("headers", {})
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        h.send_response(status)
        for k, v in headers.items():
            h.send_header(k, v)
        h.send_header("Content-Length", str(len(raw)))
        h.end_headers()
        h.wfile.write(raw)


def error(status: int, description: str = "x", **parameters) -> dict:
    return {"status": status, "json": {"ok": False, "error_code": status,
                                       "description": description,
                                       **({"parameters": parameters} if parameters else {})}}


@contextmanager
def fake_telegram() -> Iterator[FakeTelegram]:
    fake = FakeTelegram()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            try:
                fake.handle(self)
            except OSError:
                pass  # bên gửi đã bỏ kết nối

        def log_message(self, *_) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    fake.url = f"http://127.0.0.1:{server.server_port}"
    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    try:
        yield fake
    finally:
        fake.release.set()
        server.shutdown()
        server.server_close()
        time.sleep(0)
