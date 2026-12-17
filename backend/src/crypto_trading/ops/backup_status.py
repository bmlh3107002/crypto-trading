"""Tình trạng sao lưu cho Dashboard (DB-04, case 0-C04).

Service ``backup`` ghi ``status.json`` vào thư mục sao lưu; backend chỉ **đọc** (mount chỉ đọc,
``CT_BACKUP_STATUS_DIR``). Không có / hỏng / số liệu vô lý → nói rõ, **không giả là ổn**.

Trạng thái:
- ``DISABLED``: backend không được cấu hình đọc thư mục sao lưu (dev).
- ``MISSING``: chưa có ``status.json`` hoặc không đọc được / sai định dạng / giờ ở tương lai.
- ``FAILED``: lần sao lưu gần nhất lỗi.
- ``STALE``: lần thành công gần nhất cũ hơn chu kỳ + 2 giờ.
- ``OK``.

Nguồn: gold_trading@72b7dd2 ``ops/storage_health.py`` (``backup_info``). Khác: bỏ Keycloak; kiểm
chặt kiểu dữ liệu; ``finished_at`` phải có múi giờ và không ở tương lai.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from crypto_trading.common.time import Clock, utcnow

STALE_MARGIN = timedelta(hours=2)
FUTURE_TOLERANCE = timedelta(minutes=5)
MAX_STATUS_BYTES = 4096
DEFAULT_INTERVAL_H = 24

BackupState = Literal["OK", "STALE", "FAILED", "MISSING", "DISABLED"]


@dataclass(frozen=True)
class BackupInfo:
    state: BackupState
    finished_at: datetime | None = None
    file: str | None = None
    count: int | None = None
    interval_hours: int | None = None


def _int(v: object, lo: int, hi: int) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def backup_info(status_dir: str | Path | None, clock: Clock = utcnow) -> BackupInfo:
    if not status_dir:
        return BackupInfo("DISABLED")
    path = Path(status_dir) / "status.json"
    try:
        raw_bytes = path.read_bytes()
        if len(raw_bytes) > MAX_STATUS_BYTES:
            return BackupInfo("MISSING")
        raw = json.loads(raw_bytes)
        if not isinstance(raw, dict):
            return BackupInfo("MISSING")
        finished = datetime.fromisoformat(str(raw["finished_at"]).replace("Z", "+00:00"))
    except (OSError, ValueError, KeyError, TypeError):
        return BackupInfo("MISSING")
    now = clock()
    if finished.tzinfo is None or finished - now > FUTURE_TOLERANCE:
        return BackupInfo("MISSING")
    interval_h = _int(raw.get("interval_hours"), 1, 168) or DEFAULT_INTERVAL_H
    file = raw.get("file")
    file = file if isinstance(file, str) and file and len(file) <= 128 else None
    count = _int(raw.get("count"), 0, 10_000)
    result = raw.get("result")
    if result == "OK":
        state: BackupState = ("STALE" if now - finished > timedelta(hours=interval_h) + STALE_MARGIN
                              else "OK")
    elif result == "FAILED":
        state = "FAILED"
    else:
        return BackupInfo("MISSING")
    return BackupInfo(state, finished, file, count, interval_h)
