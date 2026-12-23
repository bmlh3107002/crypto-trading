"""Tải giá cho bài kiểm ``delist-1`` (BTE-09). Chỉ chạy **sau khi** khóa code.

Nguồn: kho công khai data.binance.vision, không cần khóa; mọi file so mã SHA-256 của Binance, sai mã
→ dừng. Ba bước: nến 1 phút của các lệnh; nến ngày để chọn nhóm so sánh theo giá trị giao dịch; nến
1 giờ của nhóm so sánh. Chạy lại thì bỏ qua file đã đúng mã.

    uv run python scripts/fetch_delist.py THƯ_MỤC --funding THƯ_MỤC_FUNDING --lists THƯ_MỤC_BẢNG
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fetch_funding import FILES, THREADS, get, months  # noqa: E402

from crypto_trading.backtest import delist_run as run  # noqa: E402
from crypto_trading.backtest.delist import DAY, VOLUME_DAYS  # noqa: E402

ROOT = "data/futures/um/"
Fetch = Callable[[str], bytes]


def key(name: str) -> str:
    """``X-1m-2025-04-09.zip`` → đường dẫn trong kho; ngày có đủ ba phần thì là file ngày."""
    m = re.fullmatch(r"(.+)-(1m|1h|1d)-(\d{4}-\d{2})(-\d{2})?\.zip", name)
    if m is None:
        raise ValueError(f"tên file lạ: {name}")
    return f"{ROOT}{'daily' if m[4] else 'monthly'}/klines/{m[1]}/{m[2]}/{name}"


def download(fetch: Fetch, folder: Path, name: str) -> int:
    url, path = FILES + urllib.parse.quote(key(name)), folder / name
    want = fetch(url + ".CHECKSUM").decode().split()[0]
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != want:
        body = fetch(url)
        if hashlib.sha256(body).hexdigest() != want:
            raise RuntimeError(f"{name}: sai mã SHA-256")
        path.write_bytes(body)
    return path.stat().st_size


def main(argv: list[str] | None = None, fetch: Fetch = get) -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--funding", type=Path, required=True)
    a.add_argument("--lists", type=Path, required=True)
    args = a.parse_args(argv)
    args.folder.mkdir(parents=True, exist_ok=True)
    events = run.read_events(args.lists / "su-kien.csv")
    notices = run.read_notices(args.lists / "bao-go.csv")
    spot = run.read_spot(args.funding)
    if lost := {e.symbol for e in events} - set(spot):
        raise RuntimeError(f"không có funding của {sorted(lost)}")

    def save(names: Iterable[str]) -> list[str]:
        todo = sorted(set(names))
        with ThreadPoolExecutor(THREADS) as ex:
            total = sum(ex.map(lambda n: download(fetch, args.folder, n), todo))
        print(f"{len(todo)} file, {total / 1e6:.1f} MB, đúng mã SHA-256", flush=True)
        return todo

    def listed(names: Iterable[str], interval: str) -> dict[str, list[str]]:
        todo = sorted(set(names))
        with ThreadPoolExecutor(THREADS) as ex:
            return dict(zip(todo, ex.map(lambda s: months(
                fetch, f"{ROOT}monthly/klines/{s}/{interval}/"), todo), strict=True))

    files = save(n for e in events for n in run.minute_files(e))
    need = {m for e in events
            for m in run.months((e.batch - VOLUME_DAYS) * DAY, (e.batch - 1) * DAY)}
    files += save(f"{s}-1d-{m}.zip" for s, ms in listed(spot, "1d").items()
                  for m in ms if m in need)
    volumes = run.read_volumes(args.folder.glob("*-1d-*.zip"))
    chosen = run.choose(events, volumes, notices, spot)
    # Tháng kho không có thì bỏ qua: ``ct-delist`` ghi đồng so sánh đó là "KHÔNG CÓ FILE".
    hourly = listed((c for cs in chosen for c in cs), "1h")
    files += save(f"{c}-1h-{m}.zip" for e, cs in zip(events, chosen, strict=True) for c in cs
                  for m in run.months(e.enter, e.leave) if m in hourly[c])
    (args.folder / run.CATALOG).write_text(json.dumps(
        {"files": sorted(files), "controls": chosen}, ensure_ascii=False, indent=0))
    print(f"{len(events)} lệnh, {len({c for cs in chosen for c in cs})} đồng so sánh, "
          f"{len(files)} file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
