"""Đối chiếu ``ct-carry``: viết riêng từ văn bản luật, **không** dùng code dự án (BTE-07).

Tính lại từ file zip gốc bằng cách khác (số thập phân chính xác, đi từng giờ quyết định), rồi so
từng lần mở, đóng và bốn con số xét đạt.

    python3 -I scripts/check_carry.py THƯ_MỤC_DỮ_LIỆU THƯ_MỤC_KẾT_QUẢ
"""

import collections
import csv
import datetime as dt
import json
import pathlib
import random
import sys
import zipfile
from decimal import Decimal as D

H = dt.timedelta(hours=1)
UTC = dt.timezone.utc  # noqa: UP017 — chạy được cả với Python cũ


def read(folder):
    """tên đồng → {giờ: tỉ lệ}, tên đồng → tập (năm, tháng) có Spot."""
    book = json.loads((folder / "danh-muc.json").read_text())["coins"]
    paid, spot = {}, {}
    for name, c in book.items():
        rows = {}
        for month in c["funding"]:
            with zipfile.ZipFile(folder / f"{name}-fundingRate-{month}.zip") as z:
                lines = z.read(z.namelist()[0]).decode().split()
            for line in lines:
                ms, _, value = line.split(",")
                if ms == "calc_time":
                    continue
                at = dt.datetime.fromtimestamp(int(ms) / 1000, UTC)
                near = (at + H / 2).replace(minute=0, second=0, microsecond=0)
                if abs(at - near) <= dt.timedelta(minutes=10):
                    rows[near] = min(D(value), rows.get(near, D(value)))
        paid[name] = rows
        spot[name] = {tuple(map(int, m.split("-"))) for m in c["spot_months"]}
    return paid, spot


def three_days(rows):
    """giờ quyết định → tổng funding 72 giờ; thiếu dữ liệu thì không có. So với 9 lần ngưỡng."""
    out, window = {}, collections.deque()
    for at in sorted(rows):
        window.append(at)
        if at.hour not in (0, 8, 16):
            continue
        begin = at - 72 * H
        while window[0] <= begin:
            window.popleft()
        marks = [begin, *window]
        if all(b - a <= 8 * H for a, b in zip(marks, marks[1:])):  # noqa: B905
            out[at] = sum(rows[x] for x in window)
    return out


def replay(paid, spot, first, last):
    """Danh sách (đồng, mở, đóng, lý do, [(giờ, tiền)…]) trên giá trị vị thế, chưa trừ phí."""
    total = {n: three_days(r) for n, r in paid.items()}
    queue = collections.defaultdict(list)
    for n, r in total.items():
        for at, x in r.items():
            if x >= 9 * D("0.0003") and (at.year, at.month) in spot[n]:
                queue[at].append((x, n))
    done, open_ = [], {}
    at = first
    while at <= last:
        for n in list(open_):
            x = total[n].get(at)
            why = None
            if x is None:
                why = "DATA"
            elif (at.year, at.month) not in spot[n]:
                why = "SPOT"
            elif x < 9 * D("0.0001"):
                why = "LOW"
            elif at == last:
                why = "END"
            if why:
                since = open_.pop(n)
                flows, t = [], since + H
                while t <= at:
                    if t in paid[n]:
                        flows.append((t, paid[n][t]))
                    t += H
                done.append((n, since, at, why, flows))
        if at < last:
            for _, n in sorted(queue[at], key=lambda y: (-y[0], y[1])):
                if len(open_) < 5 and n not in open_:
                    open_[n] = at
        at += 8 * H
    return done


def money(deal, cost, a, b):
    n, since, until, why, flows = deal
    total = sum((x for t, x in flows if a <= t < b), D(0))
    return total - sum(D(cost) / 2 for t in (since, until) if a <= t < b)


def yearly(total, days):
    """Mỗi suất 1/5 vốn, 2/3 suất là giá trị vị thế."""
    return float(total) * (1 / 5) * (2 / 3) * 365 / days


def four(deals, cost, main, recent, end):
    span, late = (end - main).days, (end - recent).days
    each = [(money(d, cost, main, end), d) for d in deals if d[2] >= main]
    coin = collections.Counter()
    for m, d in each:
        coin[d[0]] += m
    rest = D(0)
    if each:
        best = min(coin, key=lambda n: (-coin[n], n))
        left = sorted((m for m, d in each if d[0] != best), reverse=True)
        rest = sum(left[-(-len(each) // 100):], D(0))
    blocks = collections.defaultdict(lambda: [D(0), 0])
    day = main
    while day < end:
        blocks[day.year, (day.month - 1) // 3][1] += 1
        day += 24 * H
    for d in deals:
        for t, x in [*d[4], (d[1], -D(cost) / 2), (d[2], -D(cost) / 2)]:
            if main <= t < end:
                blocks[t.year, (t.month - 1) // 3][0] += x
    rows, rng = [(float(x), n) for x, n in blocks.values()], random.Random(7)
    means = []
    for _ in range(10000):
        pick = [rng.choice(rows) for _ in rows]
        means.append(yearly(1, 1) * sum(x for x, _ in pick) / sum(n for _, n in pick))
    means.sort()
    return {"main": yearly(sum((m for m, _ in each), D(0)), span),
            "recent": yearly(sum((money(d, cost, recent, end) for d in deals), D(0)), late),
            "trimmed": yearly(rest, span), "low": means[50], "high": means[9950]}


def main(data, result):
    def day(y, m):
        return dt.datetime(y, m, 1, tzinfo=UTC)

    paid, spot = read(pathlib.Path(data))
    end = day(2026, 12)
    deals = replay(paid, spot, day(2020, 1), end - 8 * H)
    mine = sorted((n, a.isoformat(), b.isoformat(), why, int(sum(x for _, x in f) * 10**12))
                  for n, a, b, why, f in deals)
    folder = pathlib.Path(result)
    with open(folder / "lan-mo.csv", newline="") as f:
        theirs = sorted((r["dong"], r["mo"], r["dong_luc"], r["ly_do"], int(r["funding_1e12"]))
                        for r in csv.DictReader(f))
    bad = len(set(mine) ^ set(theirs)) + abs(len(mine) - len(theirs))
    print(f"lần mở: {len(mine)} và {len(theirs)}, khác nhau {bad}")
    said = json.loads((folder / "tong-hop.json").read_text())["verdict"]
    for label, cost in (("cost_0.70", "0.007"), ("cost_0.38", "0.0038")):
        own, their = four(deals, cost, day(2022, 1), day(2025, 1), end), said[label]
        their = their | {"low": their["ci99"][0], "high": their["ci99"][1]}
        wide = own["high"] - own["low"]
        for k, x in own.items():
            # Bốc lại dùng số ngẫu nhiên khác nên chỉ cần gần; các số còn lại phải trùng.
            ok = abs(x - their[k]) <= (0.1 * wide + 1e-9 if k in ("low", "high") else 1e-9)
            bad += not ok
            print(f"  {label} {k}: {x:+.6f} và {their[k]:+.6f} {'khớp' if ok else 'LỆCH'}")
    print("KHỚP" if not bad else "KHÔNG KHỚP")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
