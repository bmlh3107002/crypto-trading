"""Tải dữ liệu cho bài kiểm ``trend-1`` (BTE-10). Chỉ chạy **sau khi** khóa code.

Nguồn: kho công khai data.binance.vision, không cần khóa; mọi file so mã SHA-256 của Binance, sai mã
→ dừng. Hai bước: nến ngày của mọi hợp đồng trong danh sách đã khóa; rồi funding của các đồng được
chọn. Chép sẵn file đã có vào thư mục thì chỉ kiểm mã, không tải lại.

    uv run python scripts/fetch_trend.py THƯ_MỤC --contracts hop-dong.csv
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_delist  # noqa: E402
import fetch_funding  # noqa: E402
from fetch_funding import FUNDING, THREADS, Fetch, get  # noqa: E402

from crypto_trading.backtest import trend_run as run  # noqa: E402

KLINES = f"{fetch_delist.ROOT}monthly/klines/"


def main(argv: list[str] | None = None, fetch: Fetch = get) -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--contracts", type=Path, required=True)
    args = a.parse_args(argv)
    args.folder.mkdir(parents=True, exist_ok=True)
    contracts = run.read_contracts(args.contracts)

    def listed(symbols: Iterable[str], prefix: str) -> dict[str, set[str]]:
        todo = sorted(set(symbols))
        with ThreadPoolExecutor(THREADS) as ex:
            return dict(zip(todo, map(set, ex.map(
                lambda s: fetch_funding.months(fetch, prefix.format(s)), todo)), strict=True))

    def save(jobs: list[tuple[str, str]], one) -> None:
        with ThreadPoolExecutor(THREADS) as ex:
            total = sum(ex.map(lambda j: one(*j), jobs))
        print(f"{len(jobs)} file, {total / 1e6:.1f} MB, đúng mã SHA-256", flush=True)

    have = listed(contracts, KLINES + "{}/1d/")
    jobs = [(s, m) for s, ms in contracts.items() for m in ms if m in have[s]]
    save(jobs, lambda s, m: fetch_delist.download(fetch, args.folder, run.daily_file(s, m)))
    files = [run.daily_file(s, m) for s, m in jobs]
    absent = [run.daily_file(s, m) for s, ms in contracts.items() for m in ms if m not in have[s]]

    wanted = run.funding_files(run.read_all(args.folder, files))
    pairs = [tuple(n[:-4].split("-fundingRate-")) for n in wanted]
    have = listed((s for s, _ in pairs), FUNDING + "{}/")
    save([(s, m) for s, m in pairs if m in have[s]],
         lambda s, m: fetch_funding.download(fetch, args.folder, s, m))
    files += [n for n, (s, m) in zip(wanted, pairs, strict=True) if m in have[s]]
    absent += [n for n, (s, m) in zip(wanted, pairs, strict=True) if m not in have[s]]

    (args.folder / run.CATALOG).write_text(json.dumps(
        {"files": sorted(files), "absent": sorted(absent)}, ensure_ascii=False, indent=0))
    print(f"{len(files)} file; kho không có {len(absent)} file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
