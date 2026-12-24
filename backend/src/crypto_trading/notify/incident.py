"""Khuôn của một sự cố (NTF-02, MAN-04): luật đếm và một lần nhìn thấy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Rule:
    """``need`` nhịp xấu liền → báo; ``good`` nhịp tốt liền → báo hết. ``repeat``: chưa hết thì nhắc
    lại sau mỗi khoảng này."""
    need: int = 1
    good: int = 30
    urgent: bool = False
    relapse_good: int = 180  # dùng thay ``good`` khi vừa hết đã bị lại
    repeat: timedelta | None = None


@dataclass(frozen=True)
class Seen:
    """Một nhịp nhìn thấy. ``bad`` = ``None``: không xét được. ``stamp``: mã của lần đo; trùng lần
    trước → vẫn là số đo cũ, không đếm thêm."""
    bad: bool | None
    lines: tuple[str, ...] = ()
    about: str = ""
    stamp: object = None
    #: Phải xấu liền ít nhất chừng này mới báo.
    hold: timedelta = timedelta(0)
    #: Càng cao càng nặng: cao hơn mức đã báo thì báo ngay, không đợi tới lượt nhắc.
    level: int = 0
    repeat: bool = True
    #: Tiêu đề khi báo hết, thay cho tiêu đề chung (vd. lệnh đã đóng chứ không phải đã có SL).
    ended: str | None = None
    #: Nhiều sự cố hết vì cùng một việc (``group`` giống nhau) → chỉ gửi một tin.
    group: str | None = None
    #: Dòng cuối ghi nơi này thay cho sàn của phần tự động (``texts.WHERE``).
    place: str | None = None


#: ``group`` của sự cố chung cho cả tài khoản: hết cùng lúc với bất kỳ nhóm nào thì khỏi gửi.
WHOLE = "*"
UNKNOWN, FINE = Seen(None), Seen(False)
