"""Đối chiếu ``ct-delist``: viết riêng từ văn bản luật, **không** dùng code dự án (BTE-09).

Tính lại từ file zip gốc bằng cách khác: chia thời gian giữ thành từng đoạn giữa hai kỳ funding,
mỗi đoạn có một mức SL cố định. Rồi so từng lệnh, nhóm so sánh và các con số xét đạt.

    python3 -I scripts/check_delist.py DỮ_LIỆU FUNDING BẢNG KẾT_QUẢ
"""

import collections
import csv
import datetime as dt
import json
import math
import pathlib
import random
import statistics as st
import sys
import zipfile

UTC = dt.timezone.utc  # noqa: UP017 — chạy được cả với Python cũ
MIN, HOUR, DAY = dt.timedelta(minutes=1), dt.timedelta(hours=1), dt.timedelta(days=1)
FEE = 0.0005
# Bảng phân phối t in sẵn trong sách thống kê, hai phía 99 % và 95 %, theo bậc tự do.
T99 = {23: 2.807, 24: 2.797, 25: 2.787}
T95 = {23: 2.069, 24: 2.064, 25: 2.060}


def when(text):
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def rows(path):
    with zipfile.ZipFile(path) as z:
        for line in z.read(z.namelist()[0]).decode().split():
            cells = line.split(",")
            if cells[0].isdigit():
                yield dt.datetime.fromtimestamp(int(cells[0]) / 1000, UTC), cells


def month_names(a, b):
    out, d = [], a.date().replace(day=1)
    while d <= b.date():
        out.append(f"{d:%Y-%m}")
        d = (d + 32 * DAY).replace(day=1)
    return out


def candles(paths):
    """giờ mở → (mở, cao, đóng, khối lượng)."""
    return {t: (float(c[1]), float(c[2]), float(c[4]), float(c[5])) for p in paths
            for t, c in rows(p)}


def fundings(paths):
    out = {}
    for p in paths:
        for t, c in rows(p):
            near = (t + HOUR / 2).replace(minute=0, second=0, microsecond=0)
            if abs(t - near) <= 10 * MIN:
                out[near] = min(float(c[2]), out.get(near, 9.0))
    return out


def sell(bars, paid, enter, leave, step, slip=0.003, stop_slip=0.01):
    """(giờ vào, giờ ra, giá vào, giá ra, chạm SL, funding, lãi) hoặc None nếu không tính được."""
    def floor(t):
        return t if step == MIN else t.replace(minute=0)

    def traded(a, b):
        return [t for t in times if a <= t < b and bars[t][3] > 0]

    begin, stop_at = floor(enter), floor(leave)
    times = sorted(t for t in bars if begin <= t < stop_at + HOUR)
    first = traded(begin, begin + HOUR)
    if not first:
        return None
    start, opened = first[0], max(enter, first[0])
    entry = bars[start][0] * (1 - slip)
    final = traded(stop_at, stop_at + HOUR)
    due = [t for t in sorted(paid) if opened < t < stop_at + HOUR]

    def price(t):
        """Giá mở của đúng phút đó, thiếu thì giá đóng gần nhất trước đó."""
        return bars[t][0] if t in bars else bars[max(x for x in times if x < t)][2]

    total, level, end = 0.0, entry * 1.4, None
    edges = [begin, *due, stop_at + HOUR]
    used = [opened.replace(minute=0)]
    for a, b in zip(edges, edges[1:]):  # noqa: B905
        if a in paid and a > opened:
            total += paid[a] * price(a) / entry
            level = min(level, entry * (1.4 + total))
            used.append(a)
        for t in traded(max(a, start), b):
            o, h = bars[t][:2]
            if o >= level or (t < stop_at and h >= level):
                end = (t, max(o, level) * (1 + stop_slip), True)
            elif t >= stop_at:
                end = (t, o * (1 + slip), False)
            if end:
                break
        if end:
            break
    if not end or (not final and not end[2]):
        return None
    held = [t for t in times if start <= t <= end[0]]
    if any(b - a > HOUR + step for a, b in zip(held, held[1:])):  # noqa: B905
        return None  # mất nến quá một giờ trong lúc đang giữ
    used.append(end[0].replace(minute=0))
    if any(b - a > 8 * HOUR for a, b in zip(used, used[1:])):  # noqa: B905
        return None
    ratio = end[1] / entry
    return opened, end[0], entry, end[1], end[2], total, (1 - FEE) + total - ratio * (1 + FEE)


def similar(target, day, turnover, notices, spot):
    """Mười đồng có giá trị giao dịch 30 ngày trước ngày báo gần nhất (theo tỉ lệ)."""
    before = [day - k * DAY for k in range(1, 31)]

    def size(s):
        got = [turnover[s].get(d, 0) for d in before]
        return math.fsum(got) if all(x > 0 for x in got) else 0

    mine, rank = size(target), []
    for s in turnover:
        near = any(abs((d - day).days) <= 30 for d in notices.get(s, []))
        if s != target and not near and f"{day:%Y-%m}" in spot.get(s, []) and size(s):
            rank.append((max(size(s) / mine, mine / size(s)), s))
    return [s for _, s in sorted(rank)[:10]]


def batches(deals):
    """ngày báo → trung bình các đồng (mỗi đồng là trung bình các lệnh gắn với nó)."""
    tree = collections.defaultdict(lambda: collections.defaultdict(list))
    for (day, target, _), d in deals.items():
        tree[day][target].append(d[-1])
    return {day: st.mean(st.mean(x) for x in v.values()) for day, v in sorted(tree.items())}


def low(xs, tail, table):
    rng, n = random.Random(99), len(xs)
    means = sorted(math.fsum(xs[int(rng.random() * n)] for _ in range(n)) / n
                   for _ in range(40_000))
    return min(means[int(40_000 * tail)], st.mean(xs) - table[n - 1] * st.stdev(xs) / math.sqrt(n))


def main(data, funding, lists, result):
    data, funding, lists, result = map(pathlib.Path, (data, funding, lists, result))
    with open(lists / "su-kien.csv", newline="") as f:
        events = list(csv.DictReader(f))
    notices = collections.defaultdict(list)
    with open(lists / "bao-go.csv", newline="") as f:
        for r in csv.DictReader(f):
            notices[r["hop_dong"]].append(when(r["bao_utc"]).replace(hour=0, minute=0))
    book = json.loads((funding / "danh-muc.json").read_text())["coins"]
    spot = {s: c["spot_months"] for s, c in book.items()}
    turnover = collections.defaultdict(dict)
    for p in data.glob("*-1d-*.zip"):
        for t, c in rows(p):
            turnover[p.name.split("-1d-")[0]][t] = float(c[7])

    mine, twice, others = {}, {}, {}
    for e in events:
        s, told = e["hop_dong"], when(e["bao_utc"])
        day = told.replace(hour=0, minute=0)
        ends = [when(e[k]) for k in ("hop_dong_dong_utc", "spot_dong_utc") if e[k]]
        enter, leave = day + DAY + 5 * MIN, min(ends) - 2 * HOUR
        dates = [day + k * DAY for k in range(1, 40) if day + k * DAY <= leave]
        bars = candles(data / f"{s}-1m-{d:%Y-%m-%d}.zip" for d in dates)
        span = month_names(enter, leave)
        paid = fundings(funding / f"{s}-fundingRate-{m}.zip" for m in span)
        got = sell(bars, paid, enter, leave, MIN)
        if not got:
            continue
        mine[day, s, s] = got
        twice[day, s, s] = sell(bars, paid, enter, leave, MIN, 0.006, 0.02)
        for c in similar(s, day, turnover, notices, spot):
            files = [data / f"{c}-1h-{m}.zip" for m in span]
            rates = [funding / f"{c}-fundingRate-{m}.zip" for m in span]
            if all(p.exists() for p in files + rates):
                got = sell(candles(files), fundings(rates), enter, leave, HOUR)
                if got:
                    others[day, s, c] = got

    bad = 0
    for name, own in (("lenh.csv", mine), ("so-sanh.csv", others)):
        with open(result / name, newline="") as f:
            said = {(dt.datetime.fromisoformat(r["bao"]).replace(hour=0, minute=0),
                     r["dong_bi_go"], r["dong_ban"]): r for r in csv.DictReader(f)}
        off = len(set(said) ^ set(own))
        for k in set(said) & set(own):
            r, d = said[k], own[k]
            same = (dt.datetime.fromisoformat(r["vao"]) == d[0]
                    and dt.datetime.fromisoformat(r["ra"]) == d[1] and int(r["cham_sl"]) == d[4]
                    and all(math.isclose(float(r[x]), y, rel_tol=1e-9, abs_tol=1e-11) for x, y in
                            (("gia_vao", d[2]), ("gia_ra", d[3]), ("funding", d[5]),
                             ("lai", d[6]))))
            if not same:
                print("  LỆCH", name, k, r, d)
            off += not same
        print(f"{name}: {len(said)} và {len(own)}, khác nhau {off}")
        bad += off

    v, a, b = json.loads((result / "tong-hop.json").read_text())["verdict"], batches(mine), {}
    b = batches(others)
    if "mean" not in v:
        enough = len(mine) >= 60 and len(a) >= 24 and set(a) == set(b)
        print("thiếu dữ liệu:", "KHỚP" if not enough and not bad else "KHÔNG KHỚP")
        return int(enough or bool(bad))
    size = 0.02 / (1.4 * 1.01 * (1 + FEE) - 1 + FEE)
    money, top, level, fall = [x * size for x in a.values()], 1.0, 1.0, 0.0
    for x in money:
        level *= 1 + x
        top = max(top, level)
        fall = max(fall, 1 - level / top)
    late = math.fsum(x for d, x in zip(a, money) if d.year >= 2025)  # noqa: B905
    less = [st.mean(batches({k: d for k, d in mine.items() if k != drop}).values())
            for drop in mine]
    gap = [a[d] - b[d] for d in a]
    exact = {"mean": st.mean(a.values()), "controls_mean": st.mean(b.values()),
             "recent_yearly": late * 365 / 699, "weight": size, "drawdown": fall,
             "without_two_best_batches": st.mean(sorted(a.values())[:-2]),
             "without_best_trade": min(less), "worst_batch_on_capital": min(money),
             "double_slip_mean": st.mean(batches(twice).values())}
    rough = {"ci99": (low(list(a.values()), 0.005, T99), st.stdev(a.values())),
             "controls_ci95": (low(gap, 0.025, T95), st.stdev(gap))}
    for k, x in exact.items():
        ok = math.isclose(x, v[k], rel_tol=1e-9, abs_tol=1e-11)
        bad += not ok
        print(f"  {k}: {x:+.6f} và {v[k]:+.6f} {'khớp' if ok else 'LỆCH'}")
    for k, (x, spread) in rough.items():  # bốc lại bằng số ngẫu nhiên khác nên chỉ cần gần
        ok = abs(x - v[k]["low"]) <= 0.02 * spread
        bad += not ok
        print(f"  {k}: {x:+.6f} và {v[k]['low']:+.6f} {'khớp' if ok else 'LỆCH'}")
    checks = [len(mine) >= 60 and len(a) >= 24, rough["ci99"][0] > 0, rough["controls_ci95"][0] > 0,
              exact["recent_yearly"] >= 0.05,
              min(exact["without_two_best_batches"], exact["without_best_trade"]) > 0,
              exact["double_slip_mean"] > 0, min(money) >= -0.03 and fall <= 0.3]
    bad += checks != list(v["checks"].values()) or all(checks) != v["passed"]
    print("bảy điều kiện:", ["đạt" if x else "KHÔNG" for x in checks])
    print("KHỚP" if not bad else "KHÔNG KHỚP")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
