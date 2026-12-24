"""Chương trình đối chiếu viết riêng cho MAN-06. Không dùng gì của ``account/trades.py``.

Cách làm khác hẳn: không đi qua từng lần khớp để "mở, đóng", mà tính khối lượng cộng dồn trước và
sau mỗi lần khớp, cắt trục thời gian ở các lần cộng dồn về 0 hoặc đổi dấu, rồi cộng từng đoạn bằng
phân số. Đọc thẳng dòng gốc của sàn.
"""

from __future__ import annotations

from collections import defaultdict
from fractions import Fraction as F
from itertools import accumulate

PAID = ("COMMISSION", "REALIZED_PNL")
LEDGER = ("REALIZED_PNL", "COMMISSION", "FUNDING_FEE", "INSURANCE_CLEAR")


def segments(raw: list[dict]) -> list[dict]:
    """``raw``: dòng ``userTrades`` của một (cặp, positionSide), đủ từ lúc chưa có vị thế."""
    raw = sorted(raw, key=lambda r: (r["time"], r["id"]))
    signed = [F(r["qty"]) * (1 if r["side"] == "BUY" else -1) for r in raw]
    after = list(accumulate(signed))
    before = [F(0), *after[:-1]]
    out: list[dict] = []
    for r, q, b, a in zip(raw, signed, before, after, strict=True):
        if b == 0 or a * b < 0:  # đoạn mới bắt đầu ở đây
            if a * b < 0:
                out[-1]["pieces"].append((r, -b))
                out[-1]["end"] = r["time"]
            out.append({"symbol": r["symbol"], "up": a > 0, "start": r["time"], "end": None,
                        "pieces": [(r, a if b != 0 else q)], "most": abs(a)})
        else:
            s = out[-1]
            s["pieces"].append((r, q))
            s["most"] = max(s["most"], abs(a))
            if a == 0:
                s["end"] = r["time"]
    return out


def trades(raw_trades: list[dict], raw_income: list[dict], price: dict[str, str]) -> list[dict]:
    groups = defaultdict(list)
    for r in raw_trades:
        groups[r["symbol"], r["positionSide"]].append(r)
    found = [s for g in groups.values() for s in segments(g)]
    money = {k: F(v) for k, v in {"USDT": "1", **price}.items()}
    by_trade = defaultdict(lambda: defaultdict(F))
    for r in raw_income:
        if r["incomeType"] in PAID:
            by_trade[r["symbol"], r["tradeId"]][r["incomeType"]] += \
                F(r["income"]) * money[r["asset"]]
    out = []
    for s in found:
        sign = 1 if s["up"] else -1
        ins = [(r, abs(q)) for r, q in s["pieces"] if q * sign > 0]
        outs = [(r, abs(q)) for r, q in s["pieces"] if q * sign < 0]
        fees = sum((by_trade[r["symbol"], str(r["id"])]["COMMISSION"] * abs(q) / F(r["qty"])
                    for r, q in s["pieces"]), F(0))
        gain = sum((by_trade[r["symbol"], str(r["id"])]["REALIZED_PNL"] for r, _ in outs), F(0))
        funding = sum((F(r["income"]) for r in raw_income if r["incomeType"] == "FUNDING_FEE"
                       and r["symbol"] == s["symbol"] and s["start"] <= r["time"]
                       and (s["end"] is None or r["time"] <= s["end"])), F(0))
        mean = [sum((F(r["price"]) * q for r, q in x), F(0)) / sum(q for _, q in x) if x else None
                for x in (ins, outs)]
        out.append({"symbol": s["symbol"], "up": s["up"], "start": s["start"], "end": s["end"],
                    "qty": s["most"], "entry": mean[0], "exit": mean[1], "fees": fees,
                    "funding": funding, "result": gain + fees + funding})
    return sorted(out, key=lambda t: (t["start"], t["symbol"], t["up"], t["end"] or 1 << 62,
                                      t["qty"]))


def booked(raw_income: list[dict], price: dict[str, str]) -> F:
    money = {k: F(v) for k, v in {"USDT": "1", **price}.items()}
    return sum((F(r["income"]) * money[r["asset"]] for r in raw_income
                if r["incomeType"] in LEDGER), F(0))
