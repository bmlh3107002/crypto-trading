"""Luồng gửi tin Telegram (NTF-01; case 8-C03 … 8-C10, 8-C14).

- Chạy riêng, không ai chờ nó: Telegram chết hay treo chỉ làm tin tới muộn.
- ``SENDING`` ghi vào DB **trước** khi gọi mạng. Không rõ tin đã tới chưa (timeout, backend tắt giữa
  chừng) → gửi lại và ghi "có thể trùng": thà trùng còn hơn mất.
- Lỗi của **đường gửi** (mất mạng, 429, sai token) làm cả hàng đợi chờ. Lỗi của **một tin**
  (Telegram chê nội dung) chỉ bỏ tin đó.
- DB hỏng → tin mới nằm trong bộ nhớ và vẫn được gửi; DB có lại thì ghi bù.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from crypto_trading.common.time import Clock, utcnow
from crypto_trading.notify import texts
from crypto_trading.notify.notice import NO_SOUND, VN, Notice, Pending, repeat_kind
from crypto_trading.notify.telegram import Outcome
from crypto_trading.storage.notices import DROPPED, FAILED, SENDING, SENT, LogRow, NoticeStore

log = logging.getLogger("crypto_trading.telegram")

TICK = 5.0
#: Telegram: một chat không quá 1 tin mỗi giây.
PACE = 1.0
BASE_RETRY, MAX_RETRY = 5.0, 300.0
#: Không rõ tin đã tới chưa: thử thưa hơn, vì mỗi lần thử có thể là một tin trùng.
MAX_RETRY_UNSURE = 900.0
#: Sai token, bot bị chặn, sai chat ID: phải có người sửa. Thỉnh thoảng thử lại, không dội.
BROKEN_RETRY = 3600.0
BROKEN = frozenset({"AUTH_FAILED", "FORBIDDEN", "CHAT_NOT_FOUND"})
#: Lỗi của riêng tin đang gửi: bỏ tin đó để không chặn các tin sau.
POISON = frozenset({"BAD_REQUEST", "SEND_BUG"})
LATE = timedelta(minutes=5)
#: Tin không nặng cũ hơn chừng này thì bỏ.
MAX_AGE = timedelta(hours=24)
#: Nhiều hơn chừng này tin thường đang chờ → gộp thành một.
MERGE_OVER = 3
#: Trần tin thường trong một khoảng.
WINDOW, WINDOW_MAX = 600.0, 10
MAX_MEMORY = 100
QUIET_FROM, QUIET_TO = 23, 7  # DEC-48, giờ VN


class Client(Protocol):
    def send(self, text: str, *, silent: bool = False) -> Outcome: ...
    def close(self) -> None: ...


def is_quiet(now: datetime) -> bool:
    h = now.astimezone(VN).hour
    return h >= QUIET_FROM or h < QUIET_TO


def choose(pending: Sequence[Pending], now: datetime,
           room: int) -> tuple[list[tuple[Pending, str]], list[Pending]]:
    """(tin bỏ kèm lý do, nhóm gửi tiếp theo). Thứ tự: tin nặng, tin có hạn, rồi tin thường theo thứ
    tự xảy ra. ``room``: còn được gửi mấy tin thường trong khoảng này."""
    over = {p.notice.closes for p in pending if p.notice.closes}
    ended: dict[str, datetime] = {}  # loại tin nhắc lại → lúc sự cố đó hết lần cuối
    for p in pending:
        if p.notice.closes:
            k = repeat_kind(p.notice.kind)
            ended[k] = max(ended.get(k, p.notice.at), p.notice.at)
    drops, live = [], []
    for p in pending:
        n = p.notice
        if n.expires_at is not None and now >= n.expires_at:
            drops.append((p, "EXPIRED"))
        elif not n.urgent and now - n.at > MAX_AGE:
            drops.append((p, "TOO_OLD"))
        elif (n.kind in ended and n.at <= ended[n.kind]) or (
                n.notice_id in over and p.attempts == 0):
            drops.append((p, "ALREADY_OVER"))  # tin "đã hết" đứng sau nói đủ cả hai đầu
        else:
            live.append(p)
    first = [p for p in live if p.notice.urgent] or \
        [p for p in live if p.notice.expires_at is not None]
    if first:
        return drops, first[:1]
    if room <= 0:
        return drops, []
    return drops, live if len(live) > MERGE_OVER else live[:1]


def compose(batch: Sequence[Pending], env: str, now: datetime) -> str:
    if len(batch) == 1:
        p, n = batch[0], batch[0].notice
        tail = []
        if now - n.at > LATE:
            tail.append(f"⏱ Tin tới trễ {(now - n.at) // timedelta(minutes=1)} phút.")
        if n.kind == "ORDER" and n.expires_at is not None:  # tính lúc gửi, không phải lúc soạn
            tail.append(f"⏳ Còn {max((n.expires_at - now) // timedelta(minutes=1), 0)} phút.")
        if p.uncertain:
            tail.append(texts.UNSURE)
        return texts.extend(n.body, tail)
    lines = [f"• {p.notice.at.astimezone(VN):%H:%M} {p.notice.title[:80]}" for p in batch[:30]]
    if len(batch) > len(lines):
        lines.append(f"… và {len(batch) - len(lines)} tin nữa.")
    if any(p.uncertain for p in batch):
        lines.append(texts.UNSURE)
    return texts.message(texts.WARN, f"CÓ {len(batch)} CẢNH BÁO", env, now,
                         [*lines, "👉 Xem tình trạng trên Dashboard."])


@dataclass(frozen=True)
class SenderState:
    """``error``: mã lỗi đang có, ``None`` = lần gửi cuối tốt hoặc chưa gửi lần nào. ``last_error``:
    lỗi gần nhất kể từ lúc khởi động, giữ lại cả khi đã gửi được."""
    last_sent_at: datetime | None = None
    error: str | None = None
    last_error: str | None = None
    error_at: datetime | None = None
    waiting: int | None = None  # số tin đang chờ; ``None`` = không đọc được hàng đợi


@dataclass
class _Held:
    """Tin nằm trong bộ nhớ vì DB hỏng."""
    pending: Pending
    message_id: int | None = None


class TelegramSender:
    def __init__(self, client: Client, store: NoticeStore, env: str, *, clock: Clock = utcnow,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self._client, self._store, self._env = client, store, env
        self._clock, self._mono = clock, monotonic
        self._lock = threading.Lock()
        self._held: list[_Held] = []
        self._unlogged: list[LogRow] = []
        self._retry_at = self._pace_at = float("-inf")
        self._failures = 0
        self._sent: deque[float] = deque()
        self._state = SenderState()
        self._loaded = False
        self._db_ok = True
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    # --- nhận tin (luồng nào cũng gọi được) -------------------------------------------------------

    def put(self, new: Sequence[Notice]) -> None:
        """Xếp vào hàng đợi, trả về ngay. DB hỏng → giữ trong bộ nhớ. Không ném lỗi."""
        if not new:
            return
        try:
            self._store.add(new)
        except Exception as e:  # noqa: BLE001 — mất DB thì càng phải báo được
            log.error("không ghi được hàng đợi tin", extra={"error_type": type(e).__name__})
            with self._lock:
                have = {h.pending.notice.notice_id for h in self._held}
                self._held += [_Held(Pending(n)) for n in new if n.notice_id not in have]
                while len(self._held) > MAX_MEMORY:
                    light = next((h for h in self._held if not h.pending.notice.urgent), None)
                    self._held.remove(light or self._held[0])
        self._wake.set()

    @property
    def state(self) -> SenderState:
        with self._lock:
            return self._state

    def _set(self, **kw) -> None:
        with self._lock:
            self._state = replace(self._state, **kw)

    # --- gửi --------------------------------------------------------------------------------------

    def run_once(self) -> bool:
        """Một nhịp, tối đa một tin. ``True`` = đã gọi Telegram. Không ném lỗi."""
        try:
            return self._run()
        except Exception as e:  # noqa: BLE001 — luồng nền không được chết
            log.error("vòng gửi tin lỗi", extra={"error_type": type(e).__name__})
            return False

    def _run(self) -> bool:
        queue, from_db = self._read()
        self._set(waiting=len(queue) if from_db else None)
        mono, now = self._mono(), self._clock()
        while self._sent and mono - self._sent[0] >= WINDOW:
            self._sent.popleft()
        drops, batch = choose(queue, now, WINDOW_MAX - len(self._sent))
        for p, why in drops:
            self._drop(p, why, now, from_db)
        if not batch or mono < max(self._retry_at, self._pace_at):
            return False
        ids = [(p.notice.notice_id, p.attempts + 1) for p in batch]
        if from_db and not self._store.write([LogRow(i, a, SENDING, now) for i, a in ids]):
            log.error("tin đang được tiến trình khác gửi")
            return False
        plain = [p for p in batch if not p.notice.urgent and p.notice.expires_at is None]
        got = self._client.send(compose(batch, self._env, now),
                                silent=not batch[0].notice.urgent and (
                                    is_quiet(now) or batch[0].notice.kind in NO_SOUND))
        self._pace_at = self._mono() + PACE
        self._after(got)
        if got.ok and plain:
            self._sent.append(self._mono())
        dead = got.error in POISON
        state = SENT if got.ok else DROPPED if dead else FAILED
        rows = [LogRow(i, a, state, self._clock(), got.error, got.uncertain, got.message_id)
                for i, a in ids]
        if from_db:
            self._unlogged = rows
            self._flush_log()
        else:
            self._held_result(batch, got, dead)
        return True

    def _read(self) -> tuple[list[Pending], bool]:
        """Hàng đợi, và có đọc được từ DB không. DB hỏng → chỉ những tin đang giữ trong bộ nhớ."""
        try:
            if not self._loaded:
                self._set(last_sent_at=self._store.last_sent())
                self._loaded = True
            # Kết quả lần gửi trước chưa ghi được: phải ghi xong mới đọc, không thì tin đã tới lại
            # bị coi là dở dang và gửi lần nữa.
            self._flush_log(strict=True)
            self._flush_held()
            queue = self._store.pending()
        except Exception as e:  # noqa: BLE001
            if self._db_ok:
                log.error("không đọc được hàng đợi tin", extra={"error_type": type(e).__name__})
            self._db_ok = False
            with self._lock:
                return [h.pending for h in self._held if h.message_id is None], False
        self._db_ok = True
        return queue, True

    def _flush_log(self, *, strict: bool = False) -> None:
        if not self._unlogged:
            return
        try:
            self._store.write(self._unlogged)
        except Exception:
            if strict:
                raise
            return
        self._unlogged = []

    def _flush_held(self) -> None:
        with self._lock:
            held = list(self._held)
        for h in held:
            n, p = h.pending.notice, h.pending
            self._store.add([n])
            if p.attempts:
                now = self._clock()
                self._store.write([
                    LogRow(n.notice_id, p.attempts, SENDING, now),
                    LogRow(n.notice_id, p.attempts, SENT, now, message_id=h.message_id)
                    if h.message_id is not None else
                    LogRow(n.notice_id, p.attempts, FAILED, now, "DB_WAS_DOWN", p.uncertain)])
            with self._lock:
                self._held = [x for x in self._held if x is not h]

    def _held_result(self, batch: Sequence[Pending], got: Outcome, dead: bool) -> None:
        ids = {p.notice.notice_id for p in batch}
        with self._lock:
            for h in [h for h in self._held if h.pending.notice.notice_id in ids]:
                if dead:
                    self._held.remove(h)
                    continue
                h.message_id = got.message_id
                h.pending = replace(h.pending, attempts=h.pending.attempts + 1,
                                    uncertain=h.pending.uncertain or got.uncertain)

    def _drop(self, p: Pending, why: str, now: datetime, from_db: bool) -> None:
        log.info("bỏ tin", extra={"kind": p.notice.kind, "reason": why})
        if from_db:
            self._store.write([LogRow(p.notice.notice_id, p.attempts + 1, DROPPED, now, why)])
            return
        with self._lock:
            self._held = [h for h in self._held if h.pending.notice != p.notice]

    def _after(self, got: Outcome) -> None:
        now, before = self._clock(), self.state.error
        if got.ok:
            self._failures = 0
            self._set(last_sent_at=now, error=None)
            if before is not None:
                log.info("gửi Telegram được lại")
            return
        self._failures += 1
        if got.wait is not None:
            wait = got.wait
        elif got.error in BROKEN:
            wait = BROKEN_RETRY
        elif got.error in POISON:
            wait = 0.0
        else:
            wait = min(BASE_RETRY * 2 ** min(self._failures - 1, 10),
                       MAX_RETRY_UNSURE if got.uncertain else MAX_RETRY)
        self._retry_at = self._mono() + wait
        self._set(error=got.error, last_error=got.error, error_at=now)
        if got.error != before:  # chỉ ghi khi đổi, không lặp mỗi lần thử
            log.log(logging.ERROR if got.error in BROKEN | POISON else logging.WARNING,
                    "gửi Telegram lỗi", extra={"error": got.error, "retry_s": wait})

    # --- luồng nền --------------------------------------------------------------------------------

    def _loop(self) -> None:
        while True:
            # Xóa tín hiệu **rồi mới** xem cờ dừng: làm ngược lại thì ``stop()`` tới đúng giữa hai
            # việc sẽ mất tín hiệu, luồng ngủ thêm cả nhịp và chạy tiếp với kết nối đã đóng.
            self._wake.clear()
            if self._stop.is_set():
                return
            sent = self.run_once()
            self._wake.wait(PACE if sent else TICK)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="ct-telegram", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                return  # còn đang gửi: đóng kết nối dưới tay nó thì nó treo tới hết giờ chờ
        self._client.close()
