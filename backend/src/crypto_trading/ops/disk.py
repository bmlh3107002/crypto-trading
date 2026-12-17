"""Theo dõi ổ đĩa (OPS-08).

Đo ổ của container backend. Trên Docker Desktop (Windows) đây là **ổ ảo của Docker**, chứa cả
volume DB — nên là số gần nhất với "DB còn chỗ ghi không" mà backend đo được mà không cần quyền
gì thêm. ``> 85 %`` → ``WARN``. Không đo được → ``UNKNOWN`` (không bao giờ coi là ổn).

Đo lúc đọc (``shutil.disk_usage`` rất nhanh), không cần luồng nền.

Nguồn: gold_trading@72b7dd2 ``ops/storage_health.py`` (``disk``). Khác: thêm trạng thái
``UNKNOWN`` tường minh; tổng dung lượng 0 / số liệu vô lý → ``UNKNOWN``.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

DISK_WARN_PCT = 85.0
#: (tên hiển thị, đường dẫn). Sao lưu (DB-04) sẽ thêm ổ chứa bản sao lưu.
DEFAULT_PATHS: tuple[tuple[str, str], ...] = (("docker", "/"),)

DiskState = Literal["OK", "WARN", "UNKNOWN"]


@dataclass(frozen=True)
class DiskUsage:
    name: str
    state: DiskState
    used_pct: float | None
    free_gb: float | None


def disk_usage(name: str, path: str | Path,
               usage: Callable[[str | Path], Any] = shutil.disk_usage) -> DiskUsage:
    try:
        u = usage(path)
        total, used, free = int(u.total), int(u.used), int(u.free)
    except (OSError, ValueError, TypeError, AttributeError):
        return DiskUsage(name, "UNKNOWN", None, None)
    if total <= 0 or used < 0 or free < 0 or used > total or free > total:
        return DiskUsage(name, "UNKNOWN", None, None)
    pct = round(used / total * 100, 1)
    return DiskUsage(name, "WARN" if pct > DISK_WARN_PCT else "OK", pct, round(free / 1e9, 1))
