"""Lối dừng khẩn cấp khi giao diện / đăng nhập hỏng (SAF-03; case 0-C23).

    docker compose exec backend ct-break-glass status
    docker compose exec backend ct-break-glass halt
    docker compose exec backend ct-break-glass halt --reason WEB_DOWN

Nguồn: gold_trading@72b7dd2 ``safety/break_glass.py``. Bỏ tài khoản (một người dùng).

CHỈ có ``halt`` và ``status``. Không bao giờ mở lại giao dịch hay đổi Mode (test quét mã nguồn
file này). Ghi thẳng vào DB qua ``SafetySupervisor`` với ``actor=break-glass``; backend đang chạy
thấy ngay ở lần kiểm kế tiếp (Safety đọc DB mỗi lần). Không cần mật khẩu: ai chạy được
``docker compose exec`` trên máy là người có quyền với máy.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from crypto_trading.common.enums import AuditOutcome, SafetyState
from crypto_trading.common.time import utcnow
from crypto_trading.contracts.records import AuditEntry
from crypto_trading.safety.supervisor import SafetySupervisor
from crypto_trading.storage.repository import SqlRepository, StaleStateError

ACTOR = "break-glass"
TRIGGER = "cli"
POLICY = "break-glass-1"
MAX_ATTEMPTS = 5
DB_VAR = "CT_DATABASE_URL"


def reason_code(raw: str | None) -> str:
    """Lý do người gõ → mã an toàn ``BREAK_GLASS`` hoặc ``BREAK_GLASS_<CHỮ_HOA>`` (≤ 64 ký tự)."""
    tail = re.sub(r"[^A-Z0-9]+", "_", (raw or "").upper()).strip("_")
    if not tail or tail == "BREAK_GLASS":
        return "BREAK_GLASS"
    tail = tail.removeprefix("BREAK_GLASS_")
    return f"BREAK_GLASS_{tail}"[:64].rstrip("_")


def halt(repo: SqlRepository, reason: str) -> str:
    """HALT. Trả ``HALTED`` (vừa chuyển) hoặc ``ALREADY`` (đã HALTED). Ghi đồng thời → thử lại."""
    sup = SafetySupervisor(repo, POLICY)
    for _ in range(MAX_ATTEMPTS):
        if sup.state is SafetyState.HALTED:
            return "ALREADY"
        try:
            sup.halt(reason, trigger_source=TRIGGER, actor=ACTOR)
        except StaleStateError:
            continue  # có tiến trình vừa ghi: đọc lại rồi thử tiếp
        try:
            repo.append_audit(AuditEntry(at=utcnow(), actor=ACTOR, action="safety.halt",
                                         outcome=AuditOutcome.ACCEPTED,
                                         payload={"reason_code": reason, "via": TRIGGER}))
        except Exception:
            pass  # HALT đã nằm trong DB; audit lỗi không được làm lệnh báo thất bại
        return "HALTED"
    raise RuntimeError(f"Không ghi được HALT sau {MAX_ATTEMPTS} lần thử")


def main(argv: list[str] | None = None, repo: SqlRepository | None = None) -> int:
    p = argparse.ArgumentParser(prog="ct-break-glass", description="Dừng khẩn cấp (chỉ HALT)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Xem trạng thái Safety")
    h = sub.add_parser("halt", help="HALT: chặn mọi lệnh mới")
    h.add_argument("--reason", default=None, help="Lý do ngắn, vd. WEB_DOWN")
    args = p.parse_args(argv)

    if repo is None:
        url = os.environ.get(DB_VAR)
        if not url:
            print(f"Thiếu {DB_VAR}: chạy lệnh này bên trong container backend.", file=sys.stderr)
            return 2
        repo = SqlRepository.from_url(url)

    try:
        if args.cmd == "status":
            last = repo.last_safety()
            st = last.to_state.value if last else SafetyState.PAUSED.value
            extra = f" (lý do {last.reason_code}, {last.at.isoformat()})" if last else ""
            print(f"Safety: {st}{extra}")
            return 0
        result = halt(repo, reason_code(args.reason))
    except Exception as e:  # DB lỗi: báo rõ loại lỗi, không in URL / thông điệp có thể chứa bí mật
        print(f"LỖI {type(e).__name__}: không đọc/ghi được DB", file=sys.stderr)
        return 1
    print("Đã HALTED" if result == "HALTED" else "Vẫn HALTED (từ trước)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
