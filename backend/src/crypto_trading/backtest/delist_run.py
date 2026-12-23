"""``ct-delist``: bán đồng vừa bị báo gỡ (BTE-09).

Luật, danh sách lệnh và điều kiện đạt đã chốt trước khi tải giá:
``docs/thiet-ke/21-ban-dong-bi-bao-go.md``.

Thư mục dữ liệu do ``scripts/fetch_delist.py`` tạo; funding lấy từ thư mục của lần thử trước. Chạy
chính thức cần code đã commit, đúng danh sách đã khóa, và không ghi đè kết quả cũ.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from math import inf, nan
from pathlib import Path
from typing import Any

from crypto_trading.backtest import delist
from crypto_trading.backtest.data import (
    DataError,
    load_bars,
    load_minutes,
    load_rates,
    minute_of,
    period,
    time_of,
)
from crypto_trading.backtest.delist import DAY, HOUR, Bars, Event, Rule, Trade
from crypto_trading.backtest.run import code_commit

CATALOG = "danh-muc.json"
LOCKED = {  # mã SHA-256 của hai bảng đã khóa cùng luật
    "su-kien.csv": "ae5381b919767f1fe90c963809bbb618701aee8b7d98481d495cc25a3802868c",
    "bao-go.csv": "f87bedd23618c0d379b87c550049859456dd5dc7cf7bcad3796e76223c189914"}


def _minute(text: str) -> int:
    return minute_of(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC))


def read_events(path: Path) -> list[Event]:
    """Đọc danh sách và tính lại giờ vào, giờ ra theo luật; lệch → dừng."""
    out = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            announced, spot = _minute(r["bao_utc"]), _minute(r["spot_dong_utc"])
            contract = _minute(r["hop_dong_dong_utc"]) if r["hop_dong_dong_utc"] else spot + 1
            enter = (announced // DAY + 1) * DAY + 5
            leave = min(contract, spot) - 2 * HOUR
            if (enter, leave) != (_minute(r["vao_utc"]), _minute(r["ra_utc"])) or (
                    leave - enter < DAY):
                raise DataError(f"{path.name}: giờ của {r['hop_dong']} không đúng luật")
            out.append(Event(r["hop_dong"], announced, enter, leave, spot < contract))
    if len({(e.symbol, e.batch) for e in out}) != len(out):
        raise DataError(f"{path.name}: có lệnh trùng")
    for a in out:
        if any(a.batch < b.batch and b.enter < a.leave for b in out):
            raise DataError(f"{path.name}: đợt của {a.symbol} chồng lên đợt sau")
    return out


def read_notices(path: Path) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["hop_dong"], []).append(_minute(r["bao_utc"]))
    return out


def months(first: int, last: int) -> list[str]:
    """Các tháng ``YYYY-MM`` phủ hai phút này, gồm cả hai đầu."""
    a, b = time_of(first), time_of(last)
    return [f"{n // 12}-{n % 12 + 1:02d}"
            for n in range(a.year * 12 + a.month - 1, b.year * 12 + b.month)]


def minute_files(e: Event) -> list[str]:
    return [f"{e.symbol}-1m-{time_of(d * DAY).date().isoformat()}.zip"
            for d in range(e.enter // DAY, e.leave // DAY + 1)]


def hour_files(e: Event, symbol: str) -> list[str]:
    return [f"{symbol}-1h-{m}.zip" for m in months(e.enter, e.leave)]


def funding_files(e: Event, symbol: str) -> list[str]:
    return [f"{symbol}-fundingRate-{m}.zip" for m in months(e.enter, e.leave)]


def read_volumes(paths: Iterable[Path]) -> dict[str, dict[int, float]]:
    """``{đồng: {ngày: giá trị giao dịch}}`` từ các file nến ngày. Không đụng tới giá."""
    out: dict[str, dict[int, float]] = {}
    for p in sorted(paths):
        symbol = p.name.rsplit("-1d-", 1)[0]
        out.setdefault(symbol, {}).update(
            (t // DAY, row[4]) for t, row in load_bars(p, symbol, "1d").items())
    return out


def read_spot(funding: Path) -> dict[str, set[str]]:
    """``{hợp đồng: các tháng có cặp Spot}`` từ danh mục của lần thử trước."""
    coins = json.loads((funding / CATALOG).read_text())["coins"]
    return {s: set(c["spot_months"]) for s, c in coins.items()}


def choose(events: Sequence[Event], volumes: Mapping[str, Mapping[int, float]],
           notices: Mapping[str, Sequence[int]], spot: Mapping[str, set[str]]) -> list[list[str]]:
    """Nhóm so sánh của từng lệnh; chỉ xét đồng có Spot trong tháng báo gỡ."""
    out = []
    for e in events:
        month = months(e.announced, e.announced)[0]
        near = {s: v for s, v in volumes.items() if s == e.symbol or month in spot.get(s, ())}
        out.append(delist.nearest(e.symbol, e.batch, near, notices))
    return out


def read_hours(paths: Sequence[Path], symbol: str) -> Bars:
    rows: dict[int, tuple[float, ...]] = {}
    for p in paths:
        rows |= load_bars(p, symbol, "1h")
    a, b = period(paths[0])[0], period(paths[-1])[1]
    none = (nan, -inf, inf, nan, 0.0)
    table = [rows.get(t, none) for t in range(a, b, HOUR)]
    state = [0 if t not in rows else 1 + (rows[t][4] > 0) for t in range(a, b, HOUR)]
    return Bars(a, HOUR, [r[0] for r in table], [r[1] for r in table], [r[3] for r in table], state)


class Store:
    """Đúng các file ghi trong danh mục, không thiếu, không thừa."""

    def __init__(self, folder: Path, funding: Path, events: Sequence[Event],
                 notices: Mapping[str, Sequence[int]]) -> None:
        self.folder, self.funding, self.events = folder, funding, events
        book = json.loads((folder / CATALOG).read_text())
        have = {p.name for p in folder.glob("*.zip")}
        if set(book["files"]) != have:
            raise DataError(f"thư mục lệch danh mục: {sorted(set(book['files']) ^ have)[:3]}")
        volumes = read_volumes(folder.glob("*-1d-*.zip"))
        self.controls = choose(events, volumes, notices, read_spot(funding))
        if self.controls != book["controls"]:
            raise DataError("nhóm so sánh chọn lại không trùng danh mục")
        need = {n for e in events for n in funding_files(e, e.symbol)}
        need |= {n for e, cs in zip(events, self.controls, strict=True) for c in cs
                 for n in funding_files(e, c) if (funding / n).exists()}
        self.digest = hashlib.sha256()
        for p in [*(folder / n for n in sorted(have)), *(funding / n for n in sorted(need))]:
            self.digest.update(p.name.encode() + hashlib.sha256(p.read_bytes()).digest())
        self.info: dict[str, Any] = {"files": len(have), "funding_files": len(need),
                                     "sha256": self.digest.hexdigest()}

    def rates(self, e: Event, symbol: str) -> dict[int, float]:
        rows, _ = load_rates([self.funding / n for n in funding_files(e, symbol)], symbol)
        return {h: float(x) for h, x in rows.items()}

    def trades(self) -> tuple[dict[str, list[Trade]], list[Trade], dict[str, list[str]]]:
        """Lệnh theo từng bộ luật, lệnh của nhóm so sánh, và những lệnh không tính được."""
        rules = {"base": delist.BASE, "doubled": delist.DOUBLED, **delist.VARIANTS}
        mine: dict[str, list[Trade]] = {k: [] for k in rules}
        others: list[Trade] = []
        missing: dict[str, list[str]] = {}

        def add(to: list[Trade], label: str, e: Event, symbol: str, b: Bars,
                rates: Mapping[int, float], rule: Rule) -> None:
            got = delist.short(e, symbol, b, rates, rule)
            if isinstance(got, Trade):
                to.append(got)
            else:
                missing.setdefault(f"{label}: {got}", []).append(
                    f"{symbol} {time_of(e.enter).date()}")

        for e, chosen in zip(self.events, self.controls, strict=True):
            b = delist.bars(load_minutes([self.folder / n for n in minute_files(e)], e.symbol))
            rates = self.rates(e, e.symbol)
            for k, rule in rules.items():
                add(mine[k], k, e, e.symbol, b, rates, rule)
            if not mine["base"] or mine["base"][-1].event is not e:
                continue  # đồng bị gỡ không tính được thì nhóm so sánh của nó cũng bỏ
            for c in chosen:
                paths = [*(self.folder / n for n in hour_files(e, c)),
                         *(self.funding / n for n in funding_files(e, c))]
                if not all(p.exists() for p in paths):
                    missing.setdefault("so sánh: KHÔNG CÓ FILE", []).append(
                        f"{c} {time_of(e.enter).date()}")
                    continue
                hours = read_hours([self.folder / n for n in hour_files(e, c)], c)
                add(others, "so sánh", e, c, hours, self.rates(e, c), delist.BASE)
        return mine, others, missing


def write_trades(path: Path, trades: Sequence[Trade]) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["bao", "dong_bi_go", "dong_ban", "vao", "ra", "gia_vao", "gia_ra", "cham_sl",
                    "funding", "lai"])
        for t in trades:
            w.writerow([time_of(t.event.announced).isoformat(), t.event.symbol, t.symbol,
                        time_of(t.opened).isoformat(), time_of(t.closed).isoformat(),
                        repr(t.entry), repr(t.exit), int(t.stopped), repr(t.funding), repr(t.net)])


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="ct-delist", description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--funding", type=Path, required=True)
    a.add_argument("--lists", type=Path, required=True, help="thư mục có su-kien.csv, bao-go.csv")
    a.add_argument("--out", type=Path, required=True, help="thư mục kết quả, chưa có")
    a.add_argument("--draft", action="store_true", help="chỉ dùng với dữ liệu giả")
    args = a.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out} đã có: không ghi đè kết quả cũ")
    commit = code_commit(args.draft)
    for name, want in LOCKED.items():
        if not args.draft and hashlib.sha256((args.lists / name).read_bytes()).hexdigest() != want:
            raise SystemExit(f"{name} khác bản đã khóa cùng luật")
    events = read_events(args.lists / "su-kien.csv")
    store = Store(args.folder, args.funding, events, read_notices(args.lists / "bao-go.csv"))
    mine, others, missing = store.trades()
    base = mine["base"]
    out = {"commit": commit, "data": store.info | {"missing": missing},
           "verdict": delist.verdict(base, mine["doubled"], others),
           "report_only": delist.report(base, others, {k: mine[k] for k in delist.VARIANTS})}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    args.out.mkdir(parents=True)
    (args.out / "tong-hop.json").write_text(text + "\n")
    write_trades(args.out / "lenh.csv", base)
    write_trades(args.out / "so-sanh.csv", others)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
