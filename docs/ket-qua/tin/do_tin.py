"""Đo biến động quanh giờ ra tin để xem lại DEC-16 và DEC-26. Chỉ đo độ rộng giá, KHÔNG tính lãi lỗ
của chiến lược nào. Dữ liệu dừng ở 30/11/2026.

Chạy trong ``backend/``:
    uv run python ../docs/ket-qua/tin/do_tin.py <thư mục nến> <ne-press.json> <BTCUSDT|ETHUSDT>

- Nến 1 phút: kho data.binance.vision, ``futures/um/monthly/klines/<cặp>/1m`` từ 01/2020.
- ``ne-press.json``: https://www.federalreserve.gov/json/ne-press.json (tải 2026-12-25).
- Ngày ra CPI, NFP, PCE, GDP trước 2025: ALFRED (St. Louis Fed), release 10, 50, 54, 53, bỏ các ngày
  chỉ chỉnh số cũ. PCE, GDP từ 2025: lịch của BEA trong ``backend/tests/data/official``.
"""
import datetime as dt
import json
import sys
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from crypto_trading.backtest.data import load_minutes

KHO, FED, SYM = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
REPO = Path(__file__).resolve().parents[3]
NY, UTC = ZoneInfo("America/New_York"), dt.UTC
START, END = dt.date(2020, 2, 15), dt.date(2026, 11, 30)


def day(s): return dt.date(2000 + int(s[:2]), int(s[2:4]), int(s[4:]))


ALFRED = {
 "cpi": "200213 200311 200410 200512 200610 200714 200812 200911 201013 201112 201210 210113 210210 210310 210413 210512 210610 210713 210811 210914 211013 211110 211210 220112 220210 220310 220412 220511 220610 220713 220810 220913 221013 221110 221213 230112 230214 230314 230412 230510 230613 230712 230810 230913 231012 231114 231212 240111 240213 240312 240410 240515 240612 240711 240814 240911 241010 241113 241211 250115 250212 250312 250410 250513 250611 250715 250812 250911 251024 251218 260113 260213 260311 260410 260512 260610 260714 260812 260911 261014 261110",
 "nfp": "200306 200403 200508 200605 200702 200807 200904 201002 201106 201204 210108 210205 210305 210402 210507 210604 210702 210806 210903 211008 211105 211203 220107 220204 220304 220401 220506 220603 220708 220805 220902 221007 221104 221202 230106 230203 230310 230407 230505 230602 230707 230804 230901 231006 231103 231208 240105 240202 240308 240405 240503 240607 240705 240802 240906 241004 241101 241206 250110 250207 250307 250404 250502 250606 250703 250801 250905 251120 251216 260109 260211 260306 260403 260508 260605 260702 260807 260904 261002 261106",
 "pce": "200228 200327 200430 200529 200626 200731 200828 201001 201030 201125 201223 210129 210226 210326 210430 210528 210625 210730 210827 211001 211029 211124 211223 220128 220225 220331 220429 220527 220630 220729 220826 220930 221028 221201 221223 230127 230224 230331 230428 230526 230630 230728 230831 230929 231027 231130 231222 240126 240229 240329 240426 240531 240628 240726 240830 240927 241031 241127 241220",
 "gdp1": "200429 200730 201029 210128 210429 210729 211028 220127 220428 220728 221027 230126 230427 230727 231026 240125 240425 240725 241030",
 "gdp23": "200227 200326 200528 200625 200827 200930 201125 201222 210225 210325 210527 210624 210826 210930 211124 211222 220224 220330 220526 220629 220825 220929 221130 221222 230223 230330 230525 230629 230830 230928 231129 231221 240228 240328 240530 240627 240829 240926 241127 241219",
}
#: Số BEA có giờ chính xác từ 2025 (có lần ra lúc 10 giờ thay vì 8 giờ 30).
BEA = json.load(open(REPO / "backend/tests/data/official/bea_dates.json"))
FIRST = {"25-01-30", "25-04-30", "25-07-30", "25-12-23", "26-02-20", "26-04-30", "26-07-30", "26-10-29"}


def ny(d, h, m): return dt.datetime.combine(d, dt.time(h, m), NY).astimezone(UTC)


events = {k: [ny(day(x), 8, 30) for x in v.split()] for k, v in ALFRED.items()}
for x in BEA["Personal Income and Outlays"]["release_dates"]:
    events["pce"].append(dt.datetime.fromisoformat(x))
for x in BEA["Gross Domestic Product"]["release_dates"]:
    events["gdp1" if x[2:10] in FIRST else "gdp23"].append(dt.datetime.fromisoformat(x))
fed = [x for x in json.loads(FED.read_text(encoding="utf-8-sig"))
       if x.get("pt") == "Monetary Policy" and int(x["d"].split()[0][-4:]) >= 2020]
timed = [(dt.datetime.strptime(x["d"], "%m/%d/%Y %I:%M:%S %p").replace(tzinfo=NY).astimezone(UTC), x["t"]) for x in fed]
fomc = sorted({t for t, s in timed if "issues FOMC statement" in s})
regular = {t for t in fomc if t.astimezone(NY).time() == dt.time(14) and t.astimezone(NY).weekday() < 5}
events["fomc"] = sorted(regular)
events["minutes"] = sorted({t for t, s in timed if s.startswith("Minutes of the Federal Open Market")})
used = {t for v in events.values() for t in v}
off = sorted({t for t, s in timed if t.date() >= START and not any(abs(t - u) <= dt.timedelta(minutes=5) for u in used)})
events["fed_off_all"] = off
#: Bốn lần tự chọn tay, chỉ để thấy trường hợp xấu.
events["fed_off_big"] = [dt.datetime(*x, tzinfo=NY).astimezone(UTC) for x in (
    (2020, 3, 3, 10, 0), (2020, 3, 15, 17, 0), (2020, 3, 23, 8, 0), (2023, 3, 12, 18, 15))]
events = {k: sorted(t for t in set(v) if START <= t.date() <= END) for k, v in events.items()}

m = load_minutes(sorted(KHO.glob(f"{SYM}-1m-*.zip")), SYM)
busy = {t.astimezone(NY).date() for v in events.values() for t in v}


def width(t, n):
    """Độ rộng giá (cao nhất / thấp nhất − 1, %) của n phút từ t; None nếu thiếu nến."""
    i = int(t.timestamp()) // 60 - m.start
    if i < 0 or i + n > len(m.high):
        return None
    hi, lo = max(m.high[i:i + n]), min(m.low[i:i + n])
    return (hi / lo - 1) * 100 if 0 < lo <= hi < float("inf") else None


def normal(t):
    """Cùng giờ New York, cùng thứ trong 6 tuần trước và sau, bỏ ngày có tin."""
    loc = t.astimezone(NY)
    for w in (-6, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 6):
        d = loc.date() + dt.timedelta(weeks=w)
        if d not in busy and d <= END:
            yield dt.datetime.combine(d, loc.time(), NY).astimezone(UTC)


BLOCKS = [(-30, 15), (-15, 10), (-5, 5), (0, 5), (5, 5), (10, 5), (15, 5), (20, 10), (30, 15), (45, 15), (60, 30), (90, 30)]
print(SYM, "| độ rộng giá so với bình thường (trung vị), và % số lần rộng từ 3 lần bình thường")
print(f"{'':12}{'n':>4} " + " ".join(f"{a:>4}..{a + n:<4}" for a, n in BLOCKS))
raw = {}
for name, ts in events.items():
    cells = []
    for a, n in BLOCKS:
        ratios, widths = [], []
        for t in ts:
            at = t + dt.timedelta(minutes=a)
            w = width(at, n)
            base = [x for c in normal(t) if (x := width(c + dt.timedelta(minutes=a), n)) is not None]
            if w is None or len(base) < 4 or median(base) <= 0:
                continue
            ratios.append(w / median(base)); widths.append(w)
        raw[name, a] = (ratios, widths)
        cells.append(f"{median(ratios):4.1f} {100 * sum(r >= 3 for r in ratios) / len(ratios):3.0f}%" if ratios else "   -    ")
    print(f"{name:12}{len(ts):>4} " + "  ".join(cells))
print("độ rộng trung vị, % giá:")
for name in events:
    print(f"{name:12}     " + "  ".join(f"{median(raw[name, a][1]):8.2f}" if raw[name, a][1] else "    -   " for a, _ in BLOCKS))
if SYM == "BTCUSDT":
    print("thông cáo Fed ngoài lịch, theo năm:", {y: sum(t.year == y for t in off) for y in range(2020, 2027)})

# Họp báo bắt đầu 14:30 New York, tức 30 phút sau thông cáo.
BLOCKS = [(30 + 10 * k, 10) for k in range(13)]
print(SYM, "FOMC, từng 10 phút từ 14:30 New York: trung vị số lần so với bình thường, % lần từ 3 lần trở lên")
print(f"{'':14}" + " ".join(f"{a:>4}..{a + n:<3}" for a, n in BLOCKS))
half = events["fomc"][len(events["fomc"]) // 2]
for name, ts in (("tất cả", events["fomc"]), ("nửa đầu", [t for t in events["fomc"] if t < half]), ("nửa sau", [t for t in events["fomc"] if t >= half])):
    cells = []
    for a, n in BLOCKS:
        r = []
        for t in ts:
            base = [x for c in normal(t) if (x := width(c + dt.timedelta(minutes=a), n)) is not None]
            w = width(t + dt.timedelta(minutes=a), n)
            if w is not None and len(base) >= 4 and median(base) > 0: r.append(w / median(base))
        cells.append(f"{median(r):4.1f} {100 * sum(x >= 3 for x in r) / len(r):3.0f}%")
    print(f"{name:9}{len(ts):>4} " + " ".join(cells))
