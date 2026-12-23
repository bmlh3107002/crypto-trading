"""Tải funding theo tháng của mọi đồng có cả Futures USDT vĩnh cửu và Spot USDT (BTE-07).

Nguồn: kho công khai data.binance.vision, không cần khóa. Ghi ``danh-muc.json`` trước, rồi tải từng
file và so với mã SHA-256 của Binance; sai mã → dừng. Chạy lại thì bỏ qua file đã đúng mã.

    uv run python scripts/fetch_funding.py THƯ_MỤC [--list-only]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
FILES = "https://data.binance.vision/"
FUNDING, SPOT = "data/futures/um/monthly/fundingRate/", "data/spot/monthly/klines/"
FIRST, LAST = "2020-01", "2026-11"
THREADS = 24
Fetch = Callable[[str], bytes]


def get(url: str) -> bytes:
    for i in range(6):
        try:
            with urllib.request.urlopen(url, timeout=15) as r:
                return r.read()
        except OSError:
            if i == 5:
                raise
            time.sleep(0.5 * 2**i)
    raise AssertionError


def _page(fetch: Fetch, **query: str) -> str:
    return fetch(f"{LIST}?{urllib.parse.urlencode(query)}").decode()


def folders(fetch: Fetch, prefix: str) -> set[str]:
    out: list[str] = []
    marker = ""
    while True:
        x = _page(fetch, prefix=prefix, delimiter="/", marker=marker)
        got = re.findall(r"<CommonPrefixes><Prefix>([^<]+)</Prefix>", x)
        out += got
        if "<IsTruncated>true" not in x or not got:
            return {d.split("/")[-2] for d in out}
        marker = got[-1]


def months(fetch: Fetch, prefix: str) -> list[str]:
    x = _page(fetch, prefix=prefix)
    if "<IsTruncated>true" in x:
        raise RuntimeError(f"danh mục quá dài: {prefix}")
    found = re.findall(r"<Key>[^<]+-(\d{4}-\d{2})\.zip</Key>", x)
    return sorted(m for m in found if FIRST <= m <= LAST)


def spot_name(perp: str, spot: Iterable[str]) -> str | None:
    """Tên cặp Spot ứng với hợp đồng; tiền tố 1000 / 1M chỉ bỏ khi không có cặp trùng tên."""
    if perp in spot:
        return perp
    m = re.match(r"^(?:1000000|1000|1M)(.+)$", perp)
    return m[1] if m and m[1] in spot else None


def catalog(fetch: Fetch) -> dict[str, dict[str, object]]:
    spot = folders(fetch, SPOT)
    pairs = {p: s for p in sorted(folders(fetch, FUNDING))
             if p.endswith("USDT") and (s := spot_name(p, spot))}
    with ThreadPoolExecutor(THREADS) as ex:
        rates = ex.map(lambda p: months(fetch, f"{FUNDING}{p}/"), pairs)
        spots = ex.map(lambda s: months(fetch, f"{SPOT}{s}/1d/"), pairs.values())
        rows = {p: {"spot": s, "funding": f, "spot_months": m}
                for (p, s), f, m in zip(pairs.items(), rates, spots, strict=True)}
    return {p: r for p, r in rows.items() if set(r["funding"]) & set(r["spot_months"])}


def download(fetch: Fetch, folder: Path, symbol: str, month: str) -> int:
    name = f"{symbol}-fundingRate-{month}.zip"
    url = FILES + urllib.parse.quote(f"{FUNDING}{symbol}/{name}")
    want, path = fetch(url + ".CHECKSUM").decode().split()[0], folder / name
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != want:
        body = fetch(url)
        if hashlib.sha256(body).hexdigest() != want:
            raise RuntimeError(f"{name}: sai mã SHA-256")
        path.write_bytes(body)
    return path.stat().st_size


def main(argv: list[str] | None = None, fetch: Fetch = get) -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("folder", type=Path)
    a.add_argument("--list-only", action="store_true")
    args = a.parse_args(argv)
    args.folder.mkdir(parents=True, exist_ok=True)
    listing = args.folder / "danh-muc.json"
    if not listing.exists():
        listing.write_text(json.dumps({"coins": catalog(fetch)}, ensure_ascii=False, indent=0))
    coins = json.loads(listing.read_text())["coins"]
    jobs = [(s, m) for s, c in coins.items() for m in c["funding"]]
    print(f"{len(coins)} đồng, {len(jobs)} file")
    if not args.list_only:
        with ThreadPoolExecutor(THREADS) as ex:
            sizes = list(ex.map(lambda j: download(fetch, args.folder, *j), jobs))
        print(f"đã có đủ {len(sizes)} file, {sum(sizes) / 1e6:.1f} MB, đúng mã SHA-256")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
