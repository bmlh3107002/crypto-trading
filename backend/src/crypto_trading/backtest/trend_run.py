"""``ct-trend``: theo xu hướng trên 20 đồng lớn (BTE-10).

Luật, danh sách hợp đồng và điều kiện đạt đã chốt trước khi chạy:
``docs/thiet-ke/22-xu-huong-20-dong.md``.

Thư mục dữ liệu do ``scripts/fetch_trend.py`` tạo. Chạy chính thức cần code đã commit, đúng danh
sách đã khóa, và không ghi đè kết quả cũ.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from math import inf, nan
from pathlib import Path
from statistics import fmean
from typing import Any

from crypto_trading.backtest import trend
from crypto_trading.backtest.data import MISSING, QUIET, TRADED, DataError, load_bars, load_rates
from crypto_trading.backtest.run import code_commit
from crypto_trading.backtest.trend import Daily, Market, Month, Result

CATALOG = "danh-muc.json"
DAY = 1440  # phút
# Mã SHA-256 của danh sách hợp đồng đã khóa cùng luật.
LOCKED = "bcbe12469017536c1d9d39ef57415ad7a1c617ebfec58660d0d76a8ada323503"


def read_contracts(path: Path) -> dict[str, list[str]]:
    """``{hợp đồng: các tháng có trong kho}``, đã trừ những cái bị loại sẵn."""
    out = {}
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            if not r["loai_vi"]:
                out[r["hop_dong"]] = between(r["thang_dau"], r["thang_cuoi"])
    return out


def between(first: str, last: str) -> list[str]:
    a, b = (int(m[:4]) * 12 + int(m[5:]) - 1 for m in (first, last))
    return [f"{n // 12}-{n % 12 + 1:02d}" for n in range(a, b + 1)]


def daily_file(symbol: str, month: str) -> str:
    return f"{symbol}-1d-{month}.zip"


def read_daily(paths: Iterable[Path], symbol: str) -> Daily:
    """Ghép các tháng; ngày không có dòng nào để là thiếu, không nội suy."""
    rows = {t // DAY: r for p in sorted(paths) for t, r in load_bars(p, symbol, "1d").items()}
    if not rows:
        raise DataError(f"{symbol}: không có nến ngày nào")
    a, z = min(rows), max(rows) + 1
    none = (nan, -inf, inf, nan, 0.0)
    table = [rows.get(d, none) for d in range(a, z)]
    state = [MISSING if d not in rows else TRADED if rows[d][4] > 0 else QUIET
             for d in range(a, z)]
    return Daily(symbol, a, *([r[i] for r in table] for i in range(5)), state)


def read_all(folder: Path, names: Iterable[str]) -> dict[str, Daily]:
    files: dict[str, list[Path]] = {}
    for n in names:
        if "-1d-" in n:
            files.setdefault(n.rsplit("-1d-", 1)[0], []).append(folder / n)
    return {s: read_daily(ps, s) for s, ps in sorted(files.items())}


def funding_files(bars: Mapping[str, Daily]) -> list[str]:
    """Funding của các đồng được chọn: tháng đó và tháng sau (kỳ 00:00 ngày đầu tháng sau)."""
    out = set()
    for a in trend.month_starts()[:-1]:
        d = trend.date_of(a)
        pair = (d.strftime("%Y-%m"), trend.date_of(a + 32).strftime("%Y-%m"))
        out |= {f"{s}-fundingRate-{m}.zip" for s in trend.choose(bars, a) for m in pair}
    return sorted(out)


def load(folder: Path, contracts: Mapping[str, Sequence[str]]) -> tuple[Market, dict[str, Any]]:
    """Đúng các file ghi trong danh mục, không thiếu, không thừa; file kho không có thì nêu tên."""
    book = json.loads((folder / CATALOG).read_text())
    have = {p.name for p in folder.glob("*.zip")}
    if set(book["files"]) != have:
        raise DataError(f"thư mục lệch danh mục: {sorted(set(book['files']) ^ have)[:3]}")
    need = {daily_file(s, m) for s, ms in contracts.items() for m in ms}
    bars = read_all(folder, have)
    need |= set(funding_files(bars))
    if need != have | set(book["absent"]) or have & set(book["absent"]):
        raise DataError("danh mục không đúng các file luật cần")
    digest = hashlib.sha256()
    for n in sorted(have):
        digest.update(n.encode() + hashlib.sha256((folder / n).read_bytes()).digest())
    rates: dict[str, dict[int, float]] = {}
    odd: Counter[str] = Counter()
    for s in bars:
        got, bad = load_rates(sorted(folder.glob(f"{s}-fundingRate-*.zip")), s)
        odd += bad
        rates[s] = {h: float(x) for h, x in got.items()}
    return trend.build(bars, rates), {
        "files": len(have), "sha256": digest.hexdigest(), "contracts": len(bars),
        "absent": sorted(book["absent"]), "odd_funding": dict(odd)}


_market: Market


def _start(market: Market) -> None:
    global _market
    _market = market


def _shifted(shift: int) -> float:
    return fmean(trend.monthly(trend.simulate(_market, trend.BASE, shift), _market.months))


def run_shifts(market: Market, workers: int | None = None) -> list[float]:
    with ProcessPoolExecutor(workers, initializer=_start, initargs=(market,)) as ex:
        return list(ex.map(_shifted, trend.shifts(), chunksize=10))


def write(path: Path, head: Sequence[str], rows: Iterable[Sequence[Any]]) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(head)
        w.writerows([repr(x) if isinstance(x, float) else x for x in r] for r in rows)


def write_all(out: Path, base: Result, months: Sequence[Month], shifted: Sequence[float]) -> None:
    def day(d: int) -> str:
        return trend.date_of(d).isoformat()

    write(out / "ngay.csv", ["ngay", "lai", "tong_vi_the", "rui_ro"],
          ((day(base.first + i), *x)
           for i, x in enumerate(zip(base.daily, base.gross, base.risk, strict=True))))
    write(out / "luot-giu.csv", ["hop_dong", "chieu", "tu", "den", "lai", "funding", "cham_sl"],
          ((h.symbol, h.side, day(h.first), day(h.last), h.pnl, h.funding, h.stops)
           for h in base.holdings))
    write(out / "dong-moi-thang.csv", ["thang", "chon", "bo_vi_thieu"],
          ((day(m.first)[:7], " ".join(m.coins), " ".join(m.dropped)) for m in months))
    write(out / "doi-lech.csv", ["doi_ngay", "lai_tb_thang"],
          zip(trend.shifts(), shifted, strict=True))


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="ct-trend", description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--contracts", type=Path, required=True, help="hop-dong.csv đã khóa")
    a.add_argument("--out", type=Path, required=True, help="thư mục kết quả, chưa có")
    a.add_argument("--draft", action="store_true", help="chỉ dùng với dữ liệu giả")
    args = a.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out} đã có: không ghi đè kết quả cũ")
    commit = code_commit(args.draft)
    if not args.draft and hashlib.sha256(args.contracts.read_bytes()).hexdigest() != LOCKED:
        raise SystemExit(f"{args.contracts.name} khác bản đã khóa cùng luật")
    market, info = load(args.folder, read_contracts(args.contracts))
    base = trend.simulate(market)
    hold = trend.simulate(market, trend.HOLD)
    shifted = run_shifts(market)
    out = {"commit": commit, "data": info,
           "verdict": trend.verdict(market, base, trend.simulate(market, trend.DOUBLED), hold,
                                    shifted),
           "report_only": trend.report(market, base, hold, {
               k: trend.simulate(market, r) for k, r in trend.VARIANTS.items()})}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    args.out.mkdir(parents=True)
    (args.out / "tong-hop.json").write_text(text + "\n")
    write_all(args.out, base, market.months, shifted)
    print(json.dumps(out["verdict"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
