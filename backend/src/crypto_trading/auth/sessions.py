"""Phiên đăng nhập + khóa tạm khi sai mật khẩu (SEC-01). Lưu **trong bộ nhớ**.

Nguồn: gold_trading@72b7dd2 ``auth/sessions.py`` (cookie chỉ chứa id ngẫu nhiên, bộ nhớ chỉ lưu băm
SHA-256 của id; hết hạn theo idle + tối đa). Bỏ giao dịch OIDC; thêm cửa sổ "đã nhập lại mật khẩu"
dùng một lần và bộ đếm khóa tạm.

Backend khởi động lại → mọi phiên mất → đăng nhập lại (mặc định an toàn). Chạy một tiến trình.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_SESSIONS = 50  # một người dùng; chặn làm đầy bộ nhớ


def _h(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class Session:
    created_at: datetime
    last_seen: datetime
    reauth_at: datetime | None = None


class SessionStore:
    def __init__(self, *, idle: timedelta, max_age: timedelta) -> None:
        self.idle = idle
        self.max_age = max_age
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _expired(self, s: Session, now: datetime) -> bool:
        return now - s.created_at > self.max_age or now - s.last_seen > self.idle

    def create(self, now: datetime) -> str:
        raw = secrets.token_urlsafe(32)
        with self._lock:
            for k, s in list(self._sessions.items()):
                if self._expired(s, now):
                    del self._sessions[k]
            if len(self._sessions) >= MAX_SESSIONS:
                oldest = min(self._sessions, key=lambda k: self._sessions[k].last_seen)
                del self._sessions[oldest]
            self._sessions[_h(raw)] = Session(created_at=now, last_seen=now)
        return raw

    def get(self, raw: str | None, now: datetime) -> Session | None:
        if not raw or len(raw) > 256:
            return None
        key = _h(raw)
        with self._lock:
            s = self._sessions.get(key)
            if s is None:
                return None
            if self._expired(s, now):
                del self._sessions[key]
                return None
            s.last_seen = now
            return s

    def delete(self, raw: str | None) -> bool:
        if not raw:
            return False
        with self._lock:
            return self._sessions.pop(_h(raw), None) is not None

    def delete_all(self) -> None:
        with self._lock:
            self._sessions.clear()

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)

    # --- nhập lại mật khẩu (dùng một lần) ---------------------------------------------------

    def mark_reauth(self, s: Session, now: datetime) -> None:
        with self._lock:
            s.reauth_at = now

    def consume_reauth(self, s: Session, now: datetime, window: timedelta) -> bool:
        """``True`` nếu đã nhập lại mật khẩu trong ``window``; luôn xóa dấu (dùng một lần)."""
        with self._lock:
            at, s.reauth_at = s.reauth_at, None
        return at is not None and timedelta(0) <= now - at <= window


class LoginThrottle:
    """Đếm sai mật khẩu **toàn cục** (một người dùng). Sai ``after`` lần liên tiếp → khóa
    ``base``, mỗi lần khóa tiếp theo nhân đôi (trần ``max_lock``). Đăng nhập đúng → đặt lại.
    Trong lúc khóa: từ chối **không cần kiểm mật khẩu** (kể cả mật khẩu đúng)."""

    def __init__(self, *, after: int, base: timedelta, max_lock: timedelta) -> None:
        if after < 1:
            raise ValueError("after ≥ 1")
        self.after = after
        self.base = base
        self.max_lock = max_lock
        self._fails = 0
        self._locks = 0
        self._until: datetime | None = None
        self._lock = threading.Lock()

    def locked_for(self, now: datetime) -> timedelta | None:
        with self._lock:
            if self._until is not None and now < self._until:
                return self._until - now
            return None

    def failure(self, now: datetime) -> timedelta | None:
        """Ghi một lần sai. Trả thời gian khóa nếu lần này kích hoạt khóa."""
        with self._lock:
            self._fails += 1
            if self._fails < self.after:
                return None
            self._fails = 0
            dur = min(self.base * (2 ** self._locks), self.max_lock)
            self._locks += 1
            self._until = now + dur
            return dur

    def success(self) -> None:
        with self._lock:
            self._fails = 0
            self._locks = 0
            self._until = None
