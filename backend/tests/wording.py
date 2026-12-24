"""Khung và chữ của tin Telegram (DEC-55). Mọi tin sinh ra trong test đều đi qua đây."""

from __future__ import annotations

import re

FOOT = re.compile(r"🕒 \d\d:\d\d · \d\d/\d\d/\d{4} · "
                  r"(Testnet|Sàn thật|Tài khoản thật|Tài khoản thử)")
#: Chữ của người lập trình. Người dùng không cần và không hiểu.
TECH = re.compile(
    r"HALT|PAUSED|ACTIVE|Safety|SHADOW|PAPER|[Cc]ontainer|[Bb]ackend|\bct-|Docker|\b418\b|\b429\b"
    r"|[A-Z]+_[A-Z]+|[a-z]Error|\blog\b|#[0-9a-f]{5}|\bDB\b|\bAPI\b|bộ lọc|cổng chặn|\|")


def content(text: str) -> str:
    """Kiểm khung trên / giữa / dưới và không có chữ kỹ thuật; trả phần giữa."""
    head, _, rest = text.partition("\n\n")
    middle, _, foot = rest.rpartition("\n\n")
    assert "\n" not in head and not head[0].isalnum() and head.partition(" ")[2], text
    assert middle.strip(), text
    assert FOOT.fullmatch(foot), text
    assert (bad := TECH.search(text)) is None, (bad, text)
    return middle
