"""Đối chiếu ``ct-trend``: viết riêng từ văn bản luật, **không** dùng code dự án (BTE-10).

Tính bằng cách khác: giữ số tiền mặt và số đồng của từng hợp đồng, mỗi lần khớp thì trừ tiền, vốn là
tiền mặt cộng giá trị số đồng. Rồi so từng ngày, từng lượt giữ, danh sách đồng mỗi tháng và các con
số xét đạt.

    python3 -I scripts/check_trend.py DỮ_LIỆU HOP_DONG.csv KẾT_QUẢ [số lần dời tín hiệu tính lại]
"""

import bisect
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

ONE = dt.timedelta(days=1)
KHUNG = [5, 10, 20, 30, 60, 90, 150, 250, 360]
FEE = 0.0005
FIRST, LAST = dt.date(2021, 4, 1), dt.date(2026, 11, 30)
# Bảng phân phối t in sẵn: hai phía 99 % với 67 bậc, hai phía 95 % với 66 bậc.
T99_67, T95_66 = 2.6512, 1.9966


def rows(path):
    with zipfile.ZipFile(path) as z:
        for line in z.read(z.namelist()[0]).decode().split():
            cells = line.split(",")
            if cells[0].isdigit():
                yield int(cells[0]), cells


class Coin:
    """Nến của một hợp đồng theo ngày; tín hiệu tính tới đâu dùng tới đó."""

    def __init__(self, name):
        self.name, self.bar, self.rate = name, {}, {}

    def finish(self):
        self.live = sorted(d for d, b in self.bar.items() if b[4] > 0)
        self.begin, self.sign, self.wild, self.order = {}, {}, {}, []
        run = []
        for d in [*self.live, None]:
            if run and (d is None or d - run[-1] != ONE):
                self.segment(run)
                run = []
            run.append(d)
        self.spot = {d: i for i, d in enumerate(self.order)}

    def segment(self, days):
        for d in days:
            self.begin[d] = days[0]
        if len(days) < 365:
            return
        close = [self.bar[d][3] for d in days]
        columns = [donchian(close, n) for n in KHUNG]
        for i in range(364, len(days)):
            change = [close[k] / close[k - 1] - 1 for k in range(i - 89, i + 1)]
            mean = math.fsum(change) / 90
            self.wild[days[i]] = math.sqrt(math.fsum((x - mean) ** 2 for x in change) / 89)
            self.sign[days[i]] = [c[i] for c in columns]
            self.order.append(days[i])

    def moved(self, d, shift):
        """Tín hiệu của ngày ``d``, lấy lùi lại ``shift`` ngày, hết thì vòng về cuối."""
        return self.sign[self.order[(self.spot[d] - shift) % len(self.order)]]


def donchian(close, n):
    """Khung n ngày với hai hàng đợi đơn điệu cho đỉnh và đáy."""
    high, low, out = collections.deque(), collections.deque(), []
    state, guard = "ngoài", None
    for i, c in enumerate(close):
        while high and close[high[-1]] <= c:
            high.pop()
        while low and close[low[-1]] >= c:
            low.pop()
        high.append(i)
        low.append(i)
        for q in (high, low):
            if q[0] <= i - n:
                q.popleft()
        if i >= n - 1:
            top, bottom = close[high[0]], close[low[0]]
            middle, old = (top + bottom) / 2, state
            if top != bottom and c in (top, bottom):
                state = "mua" if c == top else "bán"
            elif (state == "mua" and c <= guard) or (state == "bán" and c >= guard):
                state = "ngoài"
            if state != old:
                guard = middle
            elif state != "ngoài":
                guard = (max if state == "mua" else min)(guard, middle)
        out.append({"mua": 1, "bán": -1, "ngoài": 0}[state])
    return out


def month_list():
    out, d = [], FIRST
    while d <= LAST:
        nxt = (d + 32 * ONE).replace(day=1)
        out.append((d, nxt - ONE))
        d = nxt
    return out


def select(coins, first, last):
    """(đồng chọn, đồng bỏ vì thiếu dữ liệu) của tháng này."""
    score = []
    for c in coins.values():
        y = first - ONE
        if not c.bar or first > max(c.bar) or (first in c.bar and first not in c.begin):
            continue  # hợp đồng đã đóng trước tháng này
        if y in c.begin and (y - c.begin[y]).days >= 364:
            m = st.median(c.bar[first - k * ONE][4] for k in range(1, 31))
            if m >= 2_000_000:
                score.append((-m, c.name))
    good, bad = [], []
    for _, name in sorted(score)[:20]:
        c, d = coins[name], first
        while d <= last and d in c.begin and c.begin[d] < first:
            d += ONE
        end = d - ONE  # ngày giao dịch cuối cùng liền từ đầu tháng
        later = [x for x in c.live if end < x <= last]
        hole = d <= last and d not in c.bar and any(x > d for x in c.bar)
        a = dt.datetime.combine(first, dt.time())
        z = dt.datetime.combine(end + ONE, dt.time())
        marks = [a, *sorted(t for t in c.rate if a <= t <= z), z]
        gap = max((q - p for p, q in zip(marks, marks[1:])), default=ONE)  # noqa: B905
        fine = end >= first and not later and not hole and gap <= dt.timedelta(hours=8)
        (good if fine else bad).append(name)
    return good, bad


def money(coins, plan, slip=0.001, stop_slip=0.005, always=False, shift=0):
    """Chạy bằng tiền mặt và số đồng. Trả lãi, tổng vị thế, rủi ro từng ngày và các lượt giữ."""
    cash, hold, out, runs, alive = 1.0, {}, [], [], {}

    def lose(c, d):
        far = 4 * c.wild[d - ONE]
        return far, far + (1 + far) * 0.0055 + 0.0015

    for (first, last), (names, _) in plan:
        d = first
        while d <= last:
            y = d - ONE
            before = cash + math.fsum(n * coins[s].bar[y][3] for s, n in hold.items())
            now = cash + math.fsum(n * coins[s].bar[d][0] for s, n in hold.items())
            gain = collections.Counter()
            for s, n in hold.items():
                gain[s] += n * (coins[s].bar[d][0] - coins[s].bar[y][3])
            aim, turn = {}, {}
            for s in names:
                c = coins[s]
                if d not in c.begin:
                    continue
                a, b = ([1], [1]) if always else (c.moved(y, shift), c.moved_before(y, shift))
                far, _ = lose(c, d)
                year = c.wild[y] * math.sqrt(365)
                full = min(0.25 / year, 2) / 20 if year else 0.1
                aim[s] = full * st.fmean(a) if far <= 0.6 else 0.0
                turn[s] = a != b
            danger = math.fsum(abs(w) * lose(coins[s], d)[1] for s, w in aim.items())
            if danger > 0.02:
                aim = {s: w * 0.02 / danger for s, w in aim.items()}
            have = {s: n * coins[s].bar[d][0] / now for s, n in hold.items()}
            new = {}
            for s in set(aim) | set(have):
                w, h = aim.get(s, 0.0), have.get(s, 0.0)
                keep = h * w > 0 and not turn[s] and abs(w - h) <= 0.2 * abs(w)
                new[s] = h if keep else w
            new = {s: w for s, w in new.items() if w}
            if math.fsum(abs(w) * lose(coins[s], d)[1] for s, w in new.items()) > 0.02:
                new = {s: math.copysign(min(abs(w), abs(aim[s])), w) for s, w in new.items()}
            for s in set(have) | set(new):
                h, w, o = have.get(s, 0.0), new.get(s, 0.0), coins[s].bar[d][0]
                same = h * w > 0
                fresh = not same and w
                n = hold.get(s, 0.0) if new.get(s) == h else w * now / o
                cash -= (n - hold.get(s, 0.0)) * o
                part = [abs(w - h), 0] if same else [abs(h), abs(w)]
                cost = [x * now * (slip + FEE) for x in part]
                cash -= sum(cost)
                gain[s] -= cost[0]
                if gain[s]:  # phần thuộc về lượt đang giữ, trước khi mở lượt mới
                    alive[s]["lai"] += gain.pop(s) / before
                if fresh:
                    side = 1 if w > 0 else -1
                    r = alive.get(s)
                    if not r or r["chieu"] != side or r["den"] != y:
                        r = alive[s] = dict(hop_dong=s, chieu=side, tu=d, den=d, lai=0.0,
                                            funding=0.0, cham_sl=0)
                        runs.append(r)
                    r["lai"] -= cost[1] / before
                if n:
                    hold[s] = n
                    alive[s]["den"] = d
                else:
                    hold.pop(s, None)
            gross = math.fsum(map(abs, new.values()))
            danger = math.fsum(abs(w) * lose(coins[s], d)[1] for s, w in new.items())
            for s in list(hold):
                c, n, r = coins[s], hold[s], alive[s]
                o, hi, lo, close, _ = c.bar[d]
                side, far = r["chieu"], lose(c, d)[0]
                line = o * (1 - side * far)
                hit = lo <= line if side > 0 else hi >= line
                price = None
                if hit:
                    price = line * (1 - side * stop_slip)
                    r["cham_sl"] += 1
                elif d == LAST or d + ONE not in c.begin:
                    price = close * (1 - side * (slip if d == LAST else stop_slip))
                flow = 0.0
                start = dt.datetime.combine(d, dt.time())
                for k in range(1, 25):
                    x = -n * o * c.rate.get(start + dt.timedelta(hours=k), 0.0)
                    flow += min(x, 0) if hit else x
                cash += flow
                r["funding"] += flow / before
                r["lai"] += flow / before + n * ((price or close) - o) / before
                if price:
                    cash += n * price - abs(n) * price * FEE
                    r["lai"] -= abs(n) * price * FEE / before
                    del hold[s]
            after = cash + math.fsum(n * coins[s].bar[d][3] for s, n in hold.items())
            out.append((d, after / before - 1, gross, danger))
            d += ONE
    return out, runs


def before_signal(self, d, shift):
    return self.sign[self.order[(self.spot[d] - 1 - shift) % len(self.order)]]


Coin.moved_before = before_signal


def grow(xs):
    return math.exp(math.fsum(math.log1p(x) for x in xs)) - 1


def by(days, key):
    out = collections.OrderedDict()
    for d, x, *_ in days:
        out.setdefault(key(d), []).append(x)
    return [grow(v) for v in out.values()]


def line(ys, xs):
    b = st.covariance(xs, ys) / st.variance(xs) if len(set(xs)) > 1 else 0.0
    return st.fmean(ys) - b * st.fmean(xs), b


def percentile(xs, tail):
    return sorted(xs)[int(len(xs) * tail)]


def main(data, contracts, result, again="40"):
    data, result = pathlib.Path(data), pathlib.Path(result)
    with open(contracts, newline="") as f:
        names = [r["hop_dong"] for r in csv.DictReader(f) if not r["loai_vi"]]
    coins = {s: Coin(s) for s in names}
    for p in data.glob("*.zip"):
        kind = "-1d-" if "-1d-" in p.name else "-fundingRate-"
        c = coins[p.name.split(kind)[0]]
        for ms, cells in rows(p):
            t = dt.datetime(1970, 1, 1) + dt.timedelta(milliseconds=ms)
            if kind == "-1d-":
                c.bar[t.date()] = (*map(float, cells[1:5]), float(cells[7]))
            else:
                near = (t + dt.timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
                if abs(t - near) <= dt.timedelta(minutes=10):
                    c.rate[near] = min(float(cells[2]), c.rate.get(near, 9.0))
    for c in coins.values():
        c.finish()
    plan = [((a, z), select(coins, a, z)) for a, z in month_list()]
    bad = 0

    def read(name):
        with open(result / name, newline="") as f:
            return list(csv.DictReader(f))

    said = [(r["thang"], r["chon"].split(), r["bo_vi_thieu"].split())
            for r in read("dong-moi-thang.csv")]
    off = sum(x != (f"{a:%Y-%m}", *got) for x, ((a, _), got) in zip(said, plan))  # noqa: B905
    off += abs(len(said) - len(plan))
    print(f"đồng mỗi tháng: {len(said)} tháng, khác nhau {off}")
    bad += off

    def near(x, y):
        return math.isclose(float(x), y, rel_tol=1e-8, abs_tol=1e-11)

    base, runs = money(coins, plan)
    said = read("ngay.csv")
    off = abs(len(said) - len(base)) + sum(
        not (r["ngay"] == str(b[0]) and near(r["lai"], b[1]) and near(r["tong_vi_the"], b[2])
             and near(r["rui_ro"], b[3])) for r, b in zip(said, base))  # noqa: B905
    print(f"từng ngày: {len(said)} và {len(base)}, khác nhau {off}")
    bad += off
    own = {(r["hop_dong"], str(r["tu"])): r for r in runs}
    said = {(r["hop_dong"], r["tu"]): r for r in read("luot-giu.csv")}
    off = len(set(own) ^ set(said))
    for k in set(own) & set(said):
        r, x = said[k], own[k]
        off += not (int(r["chieu"]) == x["chieu"] and r["den"] == str(x["den"])
                    and int(r["cham_sl"]) == x["cham_sl"] and near(r["lai"], x["lai"])
                    and near(r["funding"], x["funding"]))
    print(f"lượt giữ: {len(said)} và {len(own)}, khác nhau {off}")
    bad += off

    def month(d):
        return d.year, d.month

    shifts = read("doi-lech.csv")
    picked = random.Random(5).sample(shifts, min(int(again), len(shifts)))
    off = sum(not near(r["lai_tb_thang"], st.fmean(by(money(
        coins, plan, shift=int(r["doi_ngay"]))[0], month))) for r in picked)
    off += sum(not 180 <= int(r["doi_ngay"]) <= 1800 for r in shifts)
    print(f"dời tín hiệu: tính lại {len(picked)} trên {len(shifts)}, khác nhau {off}")
    bad += off

    v = json.loads((result / "tong-hop.json").read_text())["verdict"]
    kept, lost = (sum(len(x[1][i]) for x in plan) for i in (0, 1))
    if "monthly_mean" not in v:
        short = lost / max(kept + lost, 1) > 0.01 or not kept
        print("thiếu dữ liệu:", "KHỚP" if short and not bad else "KHÔNG KHỚP")
        return int(not short or bool(bad))
    mine = by(base, month)
    other = by(money(coins, plan, always=True)[0], month)
    twice = by(money(coins, plan, slip=0.002, stop_slip=0.01)[0], month)
    total, coin = math.fsum(r["lai"] for r in runs), collections.Counter()
    for r in runs:
        coin[r["hop_dong"]] += r["lai"]
    ranked = sorted(r["lai"] for r in runs)
    late = [x for x, ((a, _), _) in zip(mine, plan) if a >= dt.date(2025, 4, 1)]  # noqa: B905
    level = peak = 1.0
    fall = 0.0
    for _, x, *_ in base:
        level *= 1 + x
        peak = max(peak, level)
        fall = max(fall, 1 - level / peak)
    a, b = line(mine, other)
    scores = sorted(float(r["lai_tb_thang"]) for r in shifts)
    exact = {"monthly_mean": st.fmean(mine), "recent_yearly": st.fmean(late) * 12,
             "hold_yearly": st.fmean(other) * 12, "double_slip_yearly": st.fmean(twice) * 12,
             "without_best_coin": total - max(coin.values(), default=0.0),
             "without_best_runs": math.fsum(ranked[:len(ranked) - -(-len(ranked) // 100)]),
             "worst_day": min(x[1] for x in base), "drawdown": fall,
             "worst_week": min(by(base, lambda d: d - d.weekday() * ONE)),
             "beaten": bisect.bisect_left(scores, st.fmean(mine)) / len(scores),
             "dropped": lost / (kept + lost), "coin_months": kept}
    for k, x in exact.items():
        ok = near(v[k], x)
        bad += not ok
        print(f"  {k}: {x:+.6f} và {v[k]:+.6f} {'khớp' if ok else 'LỆCH'}")
    n, rng = len(mine), random.Random(7)
    draws = [[int(rng.random() * n) for _ in range(n)] for _ in range(20_000)]
    left = [y - a - b * x for y, x in zip(mine, other)]  # noqa: B905
    middle = st.fmean(other)
    wide = math.sqrt(math.fsum(x * x for x in left) / (n - 2)
                     * (1 / n + middle**2 / ((n - 1) * st.variance(other))))
    rough = {"ci99": (min(percentile([math.fsum(mine[i] for i in d) / n for d in draws], 0.005),
                          st.fmean(mine) - T99_67 * st.stdev(mine) / math.sqrt(n)),
                      st.stdev(mine) / math.sqrt(n)),
             "alpha_ci95": (min(percentile([line([mine[i] for i in d], [other[i] for i in d])[0]
                                            for d in draws], 0.025), a - T95_66 * wide), wide)}
    for k, (x, spread) in rough.items():  # bốc lại bằng số ngẫu nhiên khác nên chỉ cần gần
        ok = abs(x - v[k]["low"]) <= 0.12 * spread
        bad += not ok
        print(f"  {k}: {x:+.6f} và {v[k]['low']:+.6f} {'khớp' if ok else 'LỆCH'}")
    checks = [exact["dropped"] <= 0.01, rough["ci99"][0] > 0, rough["alpha_ci95"][0] > 0,
              exact["beaten"] > 0.99, exact["recent_yearly"] >= 0.05,
              min(exact["without_best_coin"], exact["without_best_runs"]) > 0,
              exact["double_slip_yearly"] > 0,
              exact["worst_day"] >= -0.05 and exact["worst_week"] >= -0.10 and fall <= 0.20]
    bad += checks != list(v["checks"].values()) or all(checks) != v["passed"]
    print("tám điều kiện:", ["đạt" if x else "KHÔNG" for x in checks])
    print("KHỚP" if not bad else "KHÔNG KHỚP")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
