"""Một tin cần gửi (NTF-01)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from crypto_trading.common.time import ensure_utc
from crypto_trading.ops.logging import redact

VN = ZoneInfo("Asia/Ho_Chi_Minh")
MAX_BODY = 3000


def notice_id(kind: str, subject: str, mark: str) -> str:
    """Tất định: cùng sự việc → cùng mã, khởi động lại không sinh thêm tin."""
    return hashlib.sha256(f"{kind}|{subject}|{mark}".encode()).hexdigest()[:40]


REPEAT = "REPEAT"
#: Lệnh tập của bot tiền giả: khoảng 24 tin mỗi ngày nên không bao giờ có chuông.
BOT_DRILL = "BOT_DRILL"
NO_SOUND = frozenset({BOT_DRILL})


def repeat_kind(incident: str) -> str:
    """Loại của tin nhắc lại một sự cố chưa hết (``notices.kind`` tối đa 32 ký tự)."""
    return f"{REPEAT}:{hashlib.sha256(incident.encode()).hexdigest()[:16]}"


@dataclass(frozen=True)
class Notice:
    """``body``: khung ở ``texts.message``, dòng đầu là tiêu đề. ``urgent`` = tin nặng: có
    chuông cả ban đêm, không bao giờ bị gộp hay bỏ vì cũ. ``closes`` = mã của tin mở sự cố
    mà tin này báo hết."""
    notice_id: str
    kind: str
    at: datetime
    body: str
    urgent: bool = False
    expires_at: datetime | None = None
    closes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", ensure_utc(self.at))
        if self.expires_at is not None:
            object.__setattr__(self, "expires_at", ensure_utc(self.expires_at))
        # Không để bí mật vào DB; NUL thì Postgres từ chối cả dòng.
        body = redact(self.body.encode("utf-8", "replace").decode()).replace("\x00", "")
        object.__setattr__(self, "body", body[:MAX_BODY])

    @property
    def title(self) -> str:
        return self.body.split("\n", 1)[0]


@dataclass(frozen=True)
class Pending:
    """``attempts``: số lần đã thử. ``uncertain``: có lần thử không rõ tin đã tới hay chưa."""
    notice: Notice
    attempts: int = 0
    uncertain: bool = False
