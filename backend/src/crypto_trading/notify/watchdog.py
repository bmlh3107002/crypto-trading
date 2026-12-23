"""``ct-watchdog``: canh app từ bên ngoài, app chết thì nhắn Telegram (NTF-07, NTF-08; DEC-54, 56).

Backend chết thì không tự báo được, nên phần này chạy trong **container riêng, nhóm compose riêng**
(``docker-compose.canh-app.yml``): tắt cả nhóm ``crypto-trading`` thì nó vẫn sống. Nó chỉ gọi
``/api/health`` qua đúng cổng Dashboard; không có mật khẩu DB, không có khóa Binance, không đụng tới
giao dịch.

- Hỏi mỗi 30 giây. Hỏng ``BAD_NEEDED`` lần liền mới báo, để lúc cập nhật app không báo nhầm.
- Chết kiểu gì cũng một câu "APP KHÔNG PHẢN HỒI", nhắc lại mỗi ``NAG`` tới khi app chạy lại, rồi một
  tin chạy lại. Đang chết vì đâu thì xem log hoặc ``--check``.
- Mốc "đã báo" nằm trong file nên khởi động lại không gửi trùng; ghi **sau khi** Telegram nhận: thà
  trùng còn hơn mất.
- App chạy lại trước khi gửi được tin báo dừng → bỏ tin đó, không báo chuyện đã qua như chuyện mới.
- Máy tắt, ngủ, mất mạng hoặc Docker tắt thì phần này cũng tắt theo. Khi đó ``heartbeat`` ngừng gọi
  và dịch vụ bên ngoài báo thay (nếu người dùng đã đăng ký).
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

from crypto_trading.common.secrets import Secret
from crypto_trading.common.time import utcnow
from crypto_trading.config.telegram import TelegramSetup, load_telegram
from crypto_trading.notify import texts
from crypto_trading.notify.heartbeat import BadUrl, Heartbeat, load_heartbeat, ping
from crypto_trading.notify.sender import BROKEN, BROKEN_RETRY, POISON, is_quiet
from crypto_trading.notify.telegram import BASE_URL, Outcome, TelegramClient
from crypto_trading.ops.logging import configure_logging

log = logging.getLogger("crypto_trading.watchdog")

URL_VAR, STATE_VAR = "CT_WATCH_URL", "CT_WATCH_STATE"
TICK = 30.0
BAD_NEEDED, GOOD_NEEDED = 5, 2
#: App vẫn chết thì nhắc lại sau mỗi khoảng này (DEC-56).
NAG = timedelta(minutes=15)
#: Hai nhịp cách nhau hơn chừng này = máy vừa ngủ: đếm lại, app cũng vừa thức dậy.
GAP = timedelta(minutes=5)
TIMEOUT = httpx.Timeout(5.0)
MAX_TIME, MAX_BYTES = 10.0, 4096
RETRY, MAX_RETRY = 30.0, 600.0


@unique
class Down(StrEnum):
    NO_CONNECT = "NO_CONNECT"  # không có gì nghe ở cổng Dashboard
    NO_ANSWER = "NO_ANSWER"  # nối được nhưng không trả lời kịp; tắt riêng backend cũng ra thế này
    BACKEND = "BACKEND"  # web còn, backend không trả lời
    ODD = "ODD"  # trả lời lạ: có thể chương trình khác chiếm cổng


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


@dataclass(frozen=True)
class Told:
    """Đã báo app chết: chết từ lúc nào, lần nhắn gần nhất lúc nào."""
    since: datetime
    at: datetime


class Mark:
    """File nhớ ``Told``. Hỏng hoặc không ghi được → vẫn canh, chỉ có thể gửi trùng sau khi
    khởi động lại."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Told | None:
        try:
            raw = json.loads(self._path.read_text("utf-8"))
            since = datetime.fromisoformat(raw["down_since"])
            at = datetime.fromisoformat(raw.get("told_at") or raw["down_since"])  # file bản cũ
            return Told(since, at) if since.tzinfo is not None and at.tzinfo is not None else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("không đọc được mốc đã báo", extra={"error_type": type(e).__name__})
            return None

    def save(self, told: Told | None) -> None:
        try:
            if told is None:
                self._path.unlink(missing_ok=True)
                return
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"down_since": told.since.isoformat(),
                                       "told_at": told.at.isoformat()}), "utf-8")
            os.replace(tmp, self._path)
        except OSError as e:
            log.error("không ghi được mốc đã báo", extra={"error_type": type(e).__name__})


class Client(Protocol):
    def send(self, text: str, *, silent: bool = False) -> Outcome: ...


@dataclass
class _Try:
    """Lần gửi đang dở của một tin."""
    kind: str = ""
    fails: int = 0
    unsure: bool = False
    not_before: float = 0.0


class Watchdog:
    def __init__(self, check: Callable[[], Down | None], client: Client | None, mark: Mark,
                 env: str, *, clock: Callable[[], datetime] = utcnow,
                 mono: Callable[[], float] = time.monotonic) -> None:
        self._check, self._client, self._mark = check, client, mark
        self._env, self._clock, self._mono = env, clock, mono
        self._told = mark.load()  # khác None: đã báo app chết, chưa báo chạy lại
        self._bad = self._good = 0
        self._since: datetime | None = None
        self._up_at: datetime | None = None
        self._last: datetime | None = None
        self._try = _Try()
        #: App đang sống, hoặc người dùng đã được báo là nó chết. ``False`` thì đừng gọi dịch vụ bên
        #: ngoài: Telegram hỏng đúng lúc app chết thì họ là bên duy nhất còn báo được.
        self.covered = False

    def tick(self) -> None:
        now = self._clock()
        if self._last is not None and now - self._last >= GAP:
            self._bad = self._good = 0
        self._last = now
        why = self._check()
        if why is None:
            self._alive(now)
        else:
            self._dead(why, now)
        self.covered = why is None or (self._told is not None and self._client is not None)

    def _alive(self, now: datetime) -> None:
        self._good += 1
        self._bad = 0
        if self._good == 1:
            self._up_at = now
        if self._told is None:
            self._try = _Try()  # chưa kịp báo thì app đã chạy lại: bỏ
        elif self._good >= GOOD_NEEDED and self._send("up", self._up(now)):
            self._told = None
            self._mark.save(None)

    def _dead(self, why: Down, now: datetime) -> None:
        self._bad += 1
        self._good = 0
        if self._bad == 1:
            self._since = now
            log.warning("app không trả lời", extra={"reason": why.value})
        if self._bad < BAD_NEEDED:
            return
        t = self._told
        if t is not None and timedelta(0) <= now - t.at < NAG:
            return
        since = self._since if t is None else t.since
        # Lần đầu là tin nặng: luôn có chuông (DEC-48). Ban đêm các lần nhắc sau không chuông.
        if self._send("down" if t is None else "again", self._down(since, now),
                      silent=t is not None and is_quiet(now)):
            self._told = Told(since, now)
            self._mark.save(self._told)

    def _down(self, since: datetime, now: datetime) -> str:
        return texts.message(texts.BAD, "APP KHÔNG PHẢN HỒI", self._env, now, [
            f"Từ khoảng {texts.clock(since, now)}, đã {texts.span(now - since)}.",
            "Bot không theo dõi thị trường trong lúc này.",
            f"🔁 Nhắc lại mỗi {texts.span(NAG)} tới khi app chạy lại."])

    def _up(self, now: datetime) -> str:
        return texts.message(texts.GOOD, "APP ĐÃ CHẠY LẠI", self._env, now, [
            f"Đã dừng từ khoảng {texts.clock(self._told.since, now)} tới "
            f"{texts.clock(self._up_at, now)}, {texts.span(self._up_at - self._told.since)}.",
            "👉 Xem bot đang chạy hay tạm dừng trên Dashboard."])

    def _send(self, kind: str, text: str, *, silent: bool = False) -> bool:
        """``True`` = xong tin này (đã tới, hoặc không có chỗ để gửi)."""
        if self._client is None:
            log.warning("không gửi: chưa cài Telegram")
            return True
        if self._try.kind != kind:
            self._try = _Try(kind)
        t = self._try
        if self._mono() < t.not_before:
            return False
        # Thử tới khi chắc chắn đã tới.
        got = self._client.send(texts.extend(text, [texts.UNSURE] if t.unsure else []),
                                silent=silent)
        t.unsure |= got.uncertain
        if got.ok:
            log.info("đã gửi tin", extra={"notice": kind})
            self._try = _Try()
            return True
        t.fails += 1
        wait = got.wait if got.wait is not None else \
            BROKEN_RETRY if got.error in BROKEN | POISON else \
            min(RETRY * 2 ** min(t.fails - 1, 10), MAX_RETRY)
        t.not_before = self._mono() + wait
        log.error("chưa gửi được tin", extra={"error_code": got.error, "retry_in_s": wait})
        return False


def run(dog: Watchdog, stop: threading.Event, tick: float = TICK,
        heart: Heartbeat | None = None) -> None:
    """``heart`` đi sau ``dog`` trong cùng vòng: phần canh hỏng hoặc treo thì cũng ngừng gọi."""
    while not stop.is_set():
        try:
            dog.tick()
            if heart is not None and dog.covered:
                heart.beat()
        except Exception as e:  # noqa: BLE001 — phần canh không được chết theo; vết lỗi có thể có token
            log.error("nhịp canh lỗi", extra={"error_type": type(e).__name__})
        stop.wait(tick)


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None, *,
         base_url: str = BASE_URL, tick: float = TICK, stop: threading.Event | None = None,
         ping: Callable[[Secret], str | None] = ping) -> int:
    p = argparse.ArgumentParser(prog="ct-watchdog", description="Canh app, app chết thì nhắn tin")
    p.add_argument("--check", action="store_true", help="Hỏi app một lần rồi thoát, không gửi tin")
    once = p.parse_args(argv).check
    env = os.environ if env is None else env
    url = (env.get(URL_VAR) or "").strip().rstrip("/")
    if not url.startswith("http://"):
        print(f"Thiếu hoặc sai {URL_VAR}.", file=sys.stderr)
        return 2
    cfg = load_telegram(env)
    ready = cfg.setup is TelegramSetup.READY
    try:
        outside, bad_url = load_heartbeat(env), False
    except BadUrl:
        outside, bad_url = None, True
    if once:
        why = probe(url)
        print("App đang trả lời." if why is None else f"App KHÔNG trả lời ({why.value}).")
        print("Telegram: đã cài." if ready else f"Telegram: chưa cài xong ({cfg.setup.value}).")
        got = ping(outside) if outside is not None else None
        print("Dịch vụ bên ngoài: " + (
            "SAI địa chỉ, chép lại từ healthchecks.io." if bad_url else
            "chưa cài." if outside is None else
            "đã nối." if got is None else f"KHÔNG nối được ({got})."))
        return 0 if why is None and ready and not bad_url and got is None else 1
    configure_logging(env.get("CT_LOG_LEVEL") or "INFO")
    if stop is None:
        stop = threading.Event()
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: stop.set())
    client = TelegramClient(cfg.token, cfg.chat_id, base_url=base_url) if ready else None
    log.info("bắt đầu canh app", extra={"telegram": cfg.setup.value,
                                        "outside": "BAD_URL" if bad_url else
                                        "OFF" if outside is None else "READY"})
    run(Watchdog(lambda: probe(url), client, Mark(Path(env.get(STATE_VAR) or "canh-app.json")),
                 env.get("CT_BINANCE_ENV") or "không rõ môi trường"), stop, tick,
        Heartbeat(outside, send=ping) if outside is not None else None)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
