"""Kết nối "có mặt" của backend (DB-04, case 0-C25).

Backend giữ **một kết nối riêng** tới DB suốt thời gian chạy, trên đó giữ khóa advisory
``PRESENCE_LOCK_KEY`` (mức phiên). Hai mục đích:

1. Lệnh khôi phục (``ops/backup/restore.sh``) đếm kết nối tới DB để biết backend còn chạy không.
   Pool kết nối thường có thể trống (vd. ngay sau khi DB khởi động lại) → không đáng tin; kết nối
   "có mặt" thì luôn có → khôi phục luôn bị từ chối khi backend chạy.
2. Chỉ **một** backend chạy trên một DB (quy tắc khởi động DB-03 giả định vậy): backend thứ hai
   không lấy được khóa → không khởi động.

Mất kết nối (DB khởi động lại) → ``ensure()`` (gọi từ ``/api/health``, Docker gọi 10 s / lần) nối
lại và lấy lại khóa. Chỉ áp dụng với PostgreSQL; SQLite (test) bỏ qua.
"""

from __future__ import annotations

import logging
import threading

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import NullPool

log = logging.getLogger("crypto_trading.presence")

#: "CTBE" — khóa advisory riêng của backend crypto_trading.
PRESENCE_LOCK_KEY = 0x43544245
APPLICATION_NAME = "ct-backend-presence"


class BackendPresence:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._conn: Connection | None = None
        self._lock = threading.Lock()
        self.enabled = engine.dialect.name == "postgresql"

    @classmethod
    def from_url(cls, url: str) -> BackendPresence:
        # Engine riêng, không pool; connect_timeout ngắn để /api/health không treo khi DB chết.
        return cls(create_engine(url, poolclass=NullPool,
                                 connect_args={"connect_timeout": 3,
                                               "application_name": APPLICATION_NAME}))

    @property
    def held(self) -> bool:
        return self._conn is not None

    def acquire(self) -> bool:
        """``True`` nếu giữ được khóa. ``False`` = backend khác đang giữ (hoặc không nối được)."""
        if not self.enabled:
            return True
        with self._lock:
            return self._acquire_locked()

    def _acquire_locked(self) -> bool:
        self._close_locked()
        conn = self._engine.connect()
        try:
            got = conn.execute(text("SELECT pg_try_advisory_lock(:k)"),
                               {"k": PRESENCE_LOCK_KEY}).scalar()
            conn.commit()  # khóa mức phiên: còn sau khi giao dịch kết thúc
        except Exception:
            conn.close()
            raise
        if not got:
            conn.close()
            return False
        self._conn = conn
        return True

    def ensure(self) -> bool:
        """Kiểm kết nối còn sống; mất → nối lại + lấy lại khóa. Không bao giờ ném lỗi."""
        if not self.enabled:
            return True
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute(text("SELECT 1"))
                    self._conn.commit()
                    return True
                except Exception:
                    log.warning("mất kết nối có mặt — nối lại")
                    self._close_locked()
            try:
                ok = self._acquire_locked()
            except Exception as e:  # noqa: BLE001
                log.error("không nối lại được kết nối có mặt",
                          extra={"error_type": type(e).__name__})
                return False
            if not ok:
                log.critical("khóa có mặt đang bị tiến trình khác giữ (có backend thứ hai?)")
            return ok

    def release(self) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()  # đóng phiên → khóa advisory mức phiên tự nhả
            except Exception:  # noqa: BLE001
                pass
            self._conn = None
