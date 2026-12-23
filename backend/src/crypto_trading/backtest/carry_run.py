"""``ct-carry``: thu funding hai chân, bước 1 (BTE-07). Luật và điều kiện đạt đã chốt trước khi tải
dữ liệu: ``docs/thiet-ke/16-thu-funding-buoc-1.md``.

Thư mục dữ liệu do ``scripts/fetch_funding.py`` tạo: các file zip của Binance và ``danh-muc.json``.
Chạy chính thức cần code đã commit (``--draft`` chỉ dùng với dữ liệu giả) và không ghi đè
kết quả cũ.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from crypto_trading.backtest import carry
from crypto_trading.backtest.carry import Coin, Position, simulate, time_of
from crypto_trading.backtest.data import DataError, load_rates
from crypto_trading.backtest.run import code_commit

CATALOG = "danh-muc.json"


def _month(text: str) -> int:
    y, m = text.split("-")
    return int(y) * 12 + int(m) - 1


def load(folder: Path) -> tuple[list[Coin], dict[str, Any]]:
    """Đúng các file ghi trong danh mục, không thiếu, không thừa."""
    catalog = json.loads((folder / CATALOG).read_text())["coins"]
    want = {f"{s}-fundingRate-{m}.zip" for s, c in catalog.items() for m in c["funding"]}
    files = {p.name: p for p in folder.glob("*.zip")}
    if want != set(files):
        raise DataError(f"thiếu {len(want - set(files))} file, thừa {len(set(files) - want)} file "
                        f"so với danh mục: {sorted(want ^ set(files))[:3]}")
    digest, coins, odd = hashlib.sha256((folder / CATALOG).read_bytes()), [], Counter()
    where: dict[str, dict[str, int]] = {}
    for s, c in sorted(catalog.items()):
        paths = [files[f"{s}-fundingRate-{m}.zip"] for m in sorted(c["funding"])]
        for p in paths:
            digest.update(p.name.encode() + hashlib.sha256(p.read_bytes()).digest())
        rows, strange = load_rates(paths, s)
        if strange:
            where[s] = dict(strange)
            odd += strange
        coins.append(Coin(s, list(rows), [carry.rate(str(x)) for x in rows.values()],
                          frozenset(map(_month, c["spot_months"]))))
    info = {"coins": len(coins), "files": len(files), "sha256": digest.hexdigest(),
            "payments": sum(len(c.hours) for c in coins),
            "largest": max((abs(r) for c in coins for r in c.rates), default=0) / carry.UNIT,
            "odd_rows": dict(odd), "odd_where": where}
    return coins, info


def write_positions(path: Path, ps: Sequence[Position]) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dong", "mo", "dong_luc", "ly_do", "funding_1e12", "lai_sau_phi_1e12"])
        for p in ps:
            w.writerow([p.coin.symbol, time_of(p.opened).isoformat(), time_of(p.closed).isoformat(),
                        p.reason, p.net(0), p.net(carry.COST)])


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="ct-carry", description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--out", type=Path, required=True, help="thư mục kết quả, chưa có")
    a.add_argument("--draft", action="store_true")
    args = a.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out} đã có: không ghi đè kết quả cũ")
    commit = code_commit(args.draft)
    coins, info = load(args.folder)
    ps = simulate(coins)
    out = {"commit": commit, "data": info, "verdict": carry.verdict(ps),
           "report_only": carry.report(coins, ps)}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    args.out.mkdir(parents=True)
    (args.out / "tong-hop.json").write_text(text + "\n")
    write_positions(args.out / "lan-mo.csv", ps)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
