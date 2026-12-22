"""Chạy lại nhật ký rồi so với nhật ký thật (ORC-03, Gate GĐ2). Chỉ đọc, chạy được khi backend đang
chạy:

    docker exec ct-backend ct-replay

- **Sự kiện:** suy ra lại từ dữ liệu gốc, từ đầu → phải trùng nhật ký thật từng sự kiện, từng nội
  dung, đúng thứ tự.
- **Job:** tính lại từng job đã xong tại đúng giờ nó từng chạy → phải ra đúng kết quả đã lưu.

Mã thoát: 0 = ĐẠT, 1 = KHÔNG ĐẠT, 2 = không kiểm được (không đủ dữ liệu, DB lỗi).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select

from crypto_trading.common.time import ensure_utc, utcnow
from crypto_trading.orchestrator.events import Event
from crypto_trading.orchestrator.handlers import build_handlers
from crypto_trading.orchestrator.jobs import Handler, JobState
from crypto_trading.storage.event_log import derive, read_log
from crypto_trading.storage.repository import SqlRepository
from crypto_trading.storage.schema import job_log

#: Không xét chừng này gần đây: bộ quét có thể chưa kịp ghi.
MARGIN = timedelta(minutes=5)
SHOW = 20
DB_VAR = "CT_DATABASE_URL"


@dataclass
class Report:
    until: datetime
    events: int = 0
    jobs: int = 0
    skipped_jobs: int = 0  # bộ xử lý đã đổi phiên bản hoặc đã bỏ
    problems: list[str] = field(default_factory=list)


def _name(e: Event) -> str:
    return f"{e.event_type.value} {e.subject} {e.version} (biết lúc {e.known_at.isoformat()})"


def compare_events(logged: Sequence[Event], derived: Sequence[Event]) -> list[str]:
    a, b = {e.event_id: e for e in logged}, {e.event_id: e for e in derived}
    out = [f"chỉ có khi chạy lại: {_name(e)}" for e in derived if e.event_id not in a]
    out += [f"chỉ có ở nhật ký thật: {_name(e)}" for e in logged if e.event_id not in b]
    out += [f"khác nội dung: {_name(e)}" for e in logged
            if e.event_id in b and b[e.event_id] != e]
    if not out and list(logged) != list(derived):
        out.append("cùng sự kiện nhưng khác thứ tự")
    return out


def replay(repo: SqlRepository, handlers: Sequence[Handler], *, now: datetime) -> Report:
    r = Report(ensure_utc(now) - MARGIN)
    # Một ảnh chụp DB cho mọi truy vấn: backend ghi thêm giữa chừng không tạo khác biệt giả.
    with repo.engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        logged = read_log(conn, as_of=r.until)
        derived = derive(conn, None, r.until)
        rows = conn.execute(select(job_log).where(job_log.c.at <= r.until)
                            .order_by(job_log.c.seq)).all()
    r.events = len(logged)
    r.problems += compare_events(logged, derived)

    by_id = {e.event_id: e for e in logged}
    known = {(h.job_type, h.version): h for h in handlers}
    started = {(j.job_id, j.attempt): ensure_utc(j.at) for j in rows
               if j.state == JobState.RUNNING.value}
    seen: set[str] = set()
    for j in rows:
        if j.state != JobState.SUCCEEDED.value:
            continue
        name = f"{j.job_type}@{j.version} {j.job_id}"
        if j.job_id in seen:
            r.problems.append(f"job có hơn một kết quả: {name}")
        seen.add(j.job_id)
        event, at = by_id.get(j.event_id), started.get((j.job_id, j.attempt))
        if event is None or at is None:
            r.problems.append(f"job không có sự kiện hoặc không có lúc bắt đầu: {name}")
            continue
        if at < event.known_at:
            r.problems.append(f"job chạy trước khi biết sự kiện: {name}")
        if (h := known.get((j.job_type, j.version))) is None:
            r.skipped_jobs += 1
            continue
        r.jobs += 1
        try:
            same = json.loads(json.dumps(h.run(event, at))) == j.result
        except Exception as e:  # noqa: BLE001 — chỉ báo loại lỗi
            r.problems.append(f"job lỗi khi chạy lại ({type(e).__name__}): {name}")
            continue
        if not same:
            r.problems.append(f"job ra kết quả khác: {name}")
    return r


def main(argv: list[str] | None = None, repo: SqlRepository | None = None,
         handlers: Sequence[Handler] | None = None) -> int:
    argparse.ArgumentParser(prog="ct-replay", description=(
        "Chạy lại nhật ký sự kiện và job từ dữ liệu gốc, so với nhật ký thật (chỉ đọc)"
    )).parse_args(argv)
    if repo is None:
        url = os.environ.get(DB_VAR)
        if not url:
            print(f"Thiếu {DB_VAR}: chạy lệnh này bên trong container backend.", file=sys.stderr)
            return 2
        repo = SqlRepository.from_url(url, read_only=True)
    try:
        r = replay(repo, build_handlers(repo) if handlers is None else handlers, now=utcnow())
    except Exception as e:  # noqa: BLE001 — không in URL / thông điệp có thể chứa bí mật
        print(f"LỖI {type(e).__name__}: không chạy lại được", file=sys.stderr)
        return 2
    print(f"Xét tới {r.until.isoformat(timespec='seconds')}")
    print(f"Sự kiện trong nhật ký thật: {r.events}")
    print(f"Job tính lại: {r.jobs} (bỏ qua {r.skipped_jobs} job của bộ xử lý đã đổi hoặc đã bỏ)")
    for p in r.problems[:SHOW]:
        print(f"  - {p}")
    if len(r.problems) > SHOW:
        print(f"  … và {len(r.problems) - SHOW} chỗ khác")
    if r.problems:
        print(f"KHÔNG ĐẠT: {len(r.problems)} chỗ sai khác")
        return 1
    if not r.events:
        print("KHÔNG ĐỦ DỮ LIỆU: nhật ký chưa có sự kiện nào")
        return 2
    print("ĐẠT: chạy lại giống hệt nhật ký thật")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
