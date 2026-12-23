"""``ct-watchdog``: canh app từ bên ngoài, app dừng thì nhắn Telegram (NTF-07, DEC-54).

Backend chết thì không tự báo được, nên phần này chạy trong **container riêng, nhóm compose riêng**
(``docker-compose.canh-app.yml``): tắt cả nhóm ``crypto-trading`` thì nó vẫn sống. Nó chỉ gọi
``/api/health`` qua đúng cổng Dashboard; không có mật khẩu DB, không có khóa Binance, không đụng tới
giao dịch.

- Hỏi mỗi 30 giây. Hỏng ``BAD_NEEDED`` lần liền mới báo, để lúc cập nhật app không báo nhầm.
- Mỗi lần dừng một tin, chạy lại một tin. Mốc "đã báo" nằm trong file nên khởi động lại không gửi
  trùng; ghi **sau khi** Telegram nhận: thà trùng còn hơn mất.
- App chạy lại trước khi gửi được tin báo dừng → bỏ tin đó, không báo chuyện đã qua như chuyện mới.
- Máy tắt, ngủ, mất mạng hoặc Docker tắt thì phần này cũng tắt theo: không báo được.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum, unique
from pathlib import Path
from typing import Protocol

import httpx

from crypto_trading.common.time import utcnow
from crypto_trading.config.telegram import TelegramSetup, load_telegram
from crypto_trading.notify import texts
from crypto_trading.notify.sender import BROKEN, BROKEN_RETRY, POISON
from crypto_trading.notify.telegram import BASE_URL, Outcome, TelegramClient
from crypto_trading.ops.logging import configure_logging

log = logging.getLogger("crypto_trading.watchdog")

URL_VAR, STATE_VAR = "CT_WATCH_URL", "CT_WATCH_STATE"
TICK = 30.0
BAD_NEEDED, GOOD_NEEDED = 5, 2
#: Hai nhịp cách nhau hơn chừng này = máy vừa ngủ: đếm lại, app cũng vừa thức dậy.
GAP = timedelta(minutes=5)
TIMEOUT = httpx.Timeout(5.0)
MAX_TIME, MAX_BYTES = 10.0, 4096
RETRY, MAX_RETRY = 30.0, 600.0
UNSURE = "Có thể trùng: lần gửi trước không rõ đã tới chưa."


@unique
class Down(StrEnum):
    NO_CONNECT = "NO_CONNECT"  # không có gì nghe ở cổng Dashboard
    NO_ANSWER = "NO_ANSWER"  # nối được nhưng không trả lời kịp; tắt riêng backend cũng ra thế này
    BACKEND = "BACKEND"  # web còn, backend không trả lời
    ODD = "ODD"  # trả lời lạ: có thể chương trình khác chiếm cổng


WHY = {
    Down.NO_CONNECT: "Không kết nối được tới app từ khoảng {at}. Có thể cả nhóm container đã tắt.",
    Down.NO_ANSWER: "App không trả lời từ khoảng {at}. Backend có thể đã tắt hoặc bị treo.",
    Down.BACKEND: "Web còn mở được nhưng backend không trả lời từ khoảng {at}.",
    Down.ODD: "Cổng của app trả lời không đúng từ khoảng {at}.",
}


def probe(url: str, *, timeout: httpx.Timeout = TIMEOUT, max_time: float = MAX_TIME) -> Down | None:
    """``None`` = app đang trả lời. Không ném lỗi mạng. ``Host: localhost`` vì backend chỉ nhận tên
    miền đã khai báo."""
    end, raw = time.monotonic() + max_time, bytearray()
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as http, \
                http.stream("GET", f"{url}/api/health", headers={"Host": "localhost"}) as r:
            for chunk in r.iter_bytes():
                raw += chunk
                if len(raw) > MAX_BYTES:
                    return Down.ODD
                if time.monotonic() > end:
                    return Down.NO_ANSWER
            status = r.status_code
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return Down.NO_CONNECT
    except httpx.TimeoutException:
        return Down.NO_ANSWER
    except (httpx.HTTPError, OSError):  # Docker Desktop có thể nhận kết nối rồi cắt ngay
        return Down.NO_CONNECT
    if status in (502, 503, 504):
        return Down.BACKEND
    try:
        body = json.loads(raw)
    except ValueError:
        return Down.ODD
    return None if status == 200 and isinstance(body, dict) and body.get("status") == "ok" \
        else Down.ODD


class Mark:
    """File nhớ "đã báo app dừng, từ lúc nào". Hỏng hoặc không ghi được → vẫn canh, chỉ có thể gửi
    trùng sau khi khởi động lại."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> datetime | None:
        try:
            at = datetime.fromisoformat(json.loads(self._path.read_text("utf-8"))["down_since"])
            return at if at.tzinfo is not None else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("không đọc được mốc đã báo", extra={"error_type": type(e).__name__})
            return None

    def save(self, down_since: datetime | None) -> None:
        try:
            if down_since is None:
                self._path.unlink(missing_ok=True)
                return
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"down_since": down_since.isoformat()}), "utf-8")
            os.replace(tmp, self._path)
        except OSError as e:
            log.error("không ghi được mốc đã báo", extra={"error_type": type(e).__name__})


class Client(Protocol):
    def send(self, text: str, *, silent: bool = False) -> Outcome: ...


@dataclass
class _Try:
    """Lần gửi đang dở của một tin."""
    fails: int = 0
    unsure: bool = False
    not_before: float = 0.0


class Watchdog:
    def __init__(self, check: Callable[[], Down | None], client: Client | None, mark: Mark,
                 env: str, *, clock: Callable[[], datetime] = utcnow,
                 mono: Callable[[], float] = time.monotonic) -> None:
        self._check, self._client, self._mark = check, client, mark
        self._env, self._clock, self._mono = env, clock, mono
        self._told = mark.load()  # khác None: đã báo dừng, chưa báo chạy lại
        self._bad = self._good = 0
        self._since: datetime | None = None
        self._up_at: datetime | None = None
        self._last: datetime | None = None
        self._try = _Try()

    def tick(self) -> None:
        now = self._clock()
        if self._last is not None and now - self._last >= GAP:
            self._bad = self._good = 0
        self._last = now
        why = self._check()
        if why is None:
            self._good += 1
            self._bad = 0
            if self._good == 1:
                self._up_at = now
            if self._told is None:
                self._try = _Try()
            elif self._good >= GOOD_NEEDED and self._send(now, self._up(now)):
                self._told = None
                self._mark.save(None)
            return
        self._bad += 1
        self._good = 0
        if self._bad == 1:
            self._since = now
            log.warning("app không trả lời", extra={"reason": why.value})
        if self._told is not None:
            self._try = _Try()
        elif self._bad >= BAD_NEEDED and self._send(now, self._down(why, now)):
            self._told = self._since
            self._mark.save(self._told)

    def _down(self, why: Down, now: datetime) -> str:
        return texts.message(texts.BAD, "APP ĐÃ DỪNG", self._env, now, [
            WHY[why].format(at=texts.clock(self._since, now)),
            "Trong lúc này không có cảnh báo hay tin tóm tắt nào khác.",
            "Bật lại: mở Docker Desktop, chạy nhóm crypto-trading. Vẫn lỗi thì xem log của "
            "container ct-backend."])

    def _up(self, now: datetime) -> str:
        return texts.message(texts.GOOD, "APP ĐÃ CHẠY LẠI", self._env, now, [
            f"Đã dừng từ khoảng {texts.clock(self._told, now)} tới "
            f"{texts.clock(self._up_at, now)}, {texts.span(self._up_at - self._told)}.",
            "Xem lại trạng thái Safety trên Dashboard."])

    def _send(self, now: datetime, text: str) -> bool:
        """``True`` = xong tin này (đã tới, hoặc không có chỗ để gửi)."""
        if self._client is None:
            log.warning("không gửi: chưa cài Telegram")
            return True
        t = self._try
        if self._mono() < t.not_before:
            return False
        # App dừng là tin nặng: luôn có chuông (DEC-48), và thử tới khi chắc chắn đã tới.
        got = self._client.send(f"{text}\n{UNSURE}" if t.unsure else text)
        t.unsure |= got.uncertain
        if got.ok:
            log.info("đã gửi tin")
            self._try = _Try()
            return True
        t.fails += 1
        wait = got.wait if got.wait is not None else \
            BROKEN_RETRY if got.error in BROKEN | POISON else \
            min(RETRY * 2 ** min(t.fails - 1, 10), MAX_RETRY)
        t.not_before = self._mono() + wait
        log.error("chưa gửi được tin", extra={"error_code": got.error, "retry_in_s": wait})
        return False


def run(dog: Watchdog, stop: threading.Event, tick: float = TICK) -> None:
    while not stop.is_set():
        try:
            dog.tick()
        except Exception as e:  # noqa: BLE001 — phần canh không được chết theo; vết lỗi có thể có token
            log.error("nhịp canh lỗi", extra={"error_type": type(e).__name__})
        stop.wait(tick)


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None, *,
         base_url: str = BASE_URL, tick: float = TICK, stop: threading.Event | None = None) -> int:
    p = argparse.ArgumentParser(prog="ct-watchdog", description="Canh app, app dừng thì nhắn tin")
    p.add_argument("--check", action="store_true", help="Hỏi app một lần rồi thoát, không gửi tin")
    once = p.parse_args(argv).check
    env = os.environ if env is None else env
    url = (env.get(URL_VAR) or "").strip().rstrip("/")
    if not url.startswith("http://"):
        print(f"Thiếu hoặc sai {URL_VAR}.", file=sys.stderr)
        return 2
    cfg = load_telegram(env)
    ready = cfg.setup is TelegramSetup.READY
    if once:
        why = probe(url)
        print("App đang trả lời." if why is None else f"App KHÔNG trả lời ({why.value}).")
        print("Telegram: đã cài." if ready else f"Telegram: chưa cài xong ({cfg.setup.value}).")
        return 0 if why is None and ready else 1
    configure_logging(env.get("CT_LOG_LEVEL") or "INFO")
    if stop is None:
        stop = threading.Event()
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: stop.set())
    client = TelegramClient(cfg.token, cfg.chat_id, base_url=base_url) if ready else None
    log.info("bắt đầu canh app", extra={"telegram": cfg.setup.value})
    run(Watchdog(lambda: probe(url), client, Mark(Path(env.get(STATE_VAR) or "canh-app.json")),
                 env.get("CT_BINANCE_ENV") or "không rõ môi trường"), stop, tick)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
