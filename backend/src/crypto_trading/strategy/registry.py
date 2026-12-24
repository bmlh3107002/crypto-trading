"""Chiến lược nào được phép ra lệnh. Cổng duyệt (RSK-04) và tin Telegram (DEC-47) dùng **chung**
danh sách này."""

from __future__ import annotations

#: Chiến lược **đã qua bài kiểm**. Thêm tên ở đây là cho phép duyệt lệnh và báo vào lệnh: phải có
#: kết quả kiểm trong ``docs/thiet-ke/`` và một quyết định (DEC) người dùng duyệt.
PASSED: frozenset[str] = frozenset()
#: Đã kiểm và **không đạt**: không bao giờ được dùng, kể cả khi ai đó thêm nhầm vào danh sách trên.
FAILED = frozenset({"breakout-1"})


#: Đang chạy trong bộ job: cổng duyệt xét mọi đề xuất của chúng, kể cả loại không bao giờ được
#: duyệt, để thấy cổng chạy đúng trên tín hiệu thật. Mỗi luật một loại job riêng: chung một loại thì
#: luật này treo là luật kia dừng theo, và lần chạy tốt của luật kia che mất lỗi của luật này.
JOBS = {"breakout-1": "STRATEGY", "reversal-1": "STRATEGY_REVERSAL", "range-1": "STRATEGY_RANGE"}
RUNNING = tuple(JOBS)


#: DEC-80, DEC-88: được ra lệnh **chỉ trên sàn demo, bằng tiền giả**, để thử máy móc, mỗi tuần một
#: luật (``rotation.py``). Không nới gì cho tiền thật: hai danh sách trên không đổi. ``reversal-1``
#: và ``range-1`` chưa kiểm lần nào nên không nằm trong ``FAILED``; lãi trên demo không phải là đạt
#: (DEC-91).
DEMO_ONLY = frozenset(RUNNING)


def enabled(passed: frozenset[str] = PASSED) -> frozenset[str]:
    return passed - FAILED
