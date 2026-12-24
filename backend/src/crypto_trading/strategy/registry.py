"""Chiến lược nào được phép ra lệnh. Cổng duyệt (RSK-04) và tin Telegram (DEC-47) dùng **chung**
danh sách này."""

from __future__ import annotations

#: Chiến lược **đã qua bài kiểm**. Thêm tên ở đây là cho phép duyệt lệnh và báo vào lệnh: phải có
#: kết quả kiểm trong ``docs/thiet-ke/`` và một quyết định (DEC) người dùng duyệt.
PASSED: frozenset[str] = frozenset()
#: Đã kiểm và **không đạt**: không bao giờ được dùng, kể cả khi ai đó thêm nhầm vào danh sách trên.
FAILED = frozenset({"breakout-1"})


#: Đang chạy trong bộ job: cổng duyệt xét mọi đề xuất của chúng, kể cả loại không bao giờ được
#: duyệt, để thấy cổng chạy đúng trên tín hiệu thật.
RUNNING = ("breakout-1",)


#: DEC-80: được ra lệnh **chỉ trên sàn demo, bằng tiền giả**, để thử máy móc. Không nới gì cho tiền
#: thật: hai danh sách trên không đổi.
DEMO_ONLY = frozenset({"breakout-1"})


def enabled(passed: frozenset[str] = PASSED) -> frozenset[str]:
    return passed - FAILED
