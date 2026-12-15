"""Sinh định danh (CORE-04).

Nguồn: gold_trading@72b7dd2 ``backend/src/gold_trading/common/ids.py``. Thêm: kiểm tiền tố.

``new_id`` là ID **ngẫu nhiên** cho bản ghi sự kiện (chuyển trạng thái Safety, audit...). ID cần
**tất định** để chống trùng (``jobKey``, ``newClientOrderId``) không dùng hàm này — làm ở giai đoạn
dùng tới, sinh từ nội dung quyết định.
"""

from __future__ import annotations

import re
import uuid

_PREFIX = re.compile(r"[a-z][a-z0-9]{0,15}")


def new_id(prefix: str) -> str:
    """ID ngẫu nhiên có tiền tố dễ đọc, ví dụ ``st_3f2a…`` (32 ký tự hex của UUID4)."""
    if not isinstance(prefix, str) or not _PREFIX.fullmatch(prefix):
        raise ValueError(f"tiền tố ID không hợp lệ: {prefix!r} (chữ thường/số, 1–16 ký tự)")
    return f"{prefix}_{uuid.uuid4().hex}"
