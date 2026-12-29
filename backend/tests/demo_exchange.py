"""Sàn demo giả có trạng thái (EXE-02): vị thế, lệnh, SL, số dư, thời gian chạy theo từng lần gọi.

``fault[(method, path)]`` là danh sách tác động, dùng dần từng lần gọi:
- ``("lost", loi)``: sàn **đã làm** nhưng trả lời bị mất · ``("drop", loi)``: chưa tới sàn
- ``("answer", response)``: trả câu này, không làm gì · ``None``: bình thường
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

import httpx

D = Decimal
FIX = Path(__file__).resolve().parents[2] / "binance_gateway/tests/fixtures"
#: ``exchangeInfo`` thật của Testnet.
INFO = json.loads((FIX / "exchange_info_testnet_2026-12-15.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
FEE = D("0.0004")


def bad(code: int, status: int = 400) -> httpx.Response:
    return httpx.Response(status, json={"code": code, "msg": "x"})


class DemoExchange:
    def __init__(self, info: dict[str, Any] | None = None) -> None:
        self.t = 0.0
        self.slept = 0.0  # máy ngủ: giờ thật chạy, đồng hồ đếm giây của máy thì không
        self.latency = 0.05
        self.price = {"ETHUSDT": D("1550.00"), "BTCUSDT": D("46800.00")}
        self.slip = D("0.10")  # mua đắt hơn, bán rẻ hơn giá đánh dấu
        self.wallet = D("5000")
        self.amt: dict[str, Decimal] = defaultdict(Decimal)
        self.entry: dict[str, Decimal] = {}
        self.orders: list[dict[str, Any]] = []
        self.algos: list[dict[str, Any]] = []
        self.trades: list[dict[str, Any]] = []
        self.margin = {"marginType": "CROSSED", "leverage": 20}
        self.config = {"dualSidePosition": False, "multiAssetsMargin": False}
        self.info = info or INFO
        self.fault: dict[tuple[str, str], list[Any]] = defaultdict(list)
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.next_id = 100
        # Mặc định như sàn demo thật ngày 2026-12-24 (thiết kế 28).
        self.stop_needs_position = True
        self.one_close_all = True
        self.unique_order_ids = False
        self.stop_dies_with_position = True
        self.gives_avg_price = False
        self.stops_block_closing = False  # -2022 "conflicts with existing open orders"
        self.fill_ratio = D(1)  # thị trường cạn: lệnh chỉ khớp một phần rồi hết hiệu lực
        self.position_lag = 0.0  # vị thế trên danh sách trễ bao lâu
        self.fills_lag = 0.0  # lịch sử khớp trễ bao lâu
        # SL vừa chạm: trong chừng này sàn còn trả trạng thái cũ, chưa có số lệnh sinh ra.
        self.fired_lag = 0.0
        self.fired_shown: str | None = "TRIGGERING"  # ``None`` = trả "không có lệnh này"
        self.order_lag = 0.0  # hỏi một lệnh theo số của sàn trễ bao lâu
        self.limits: list[dict[str, Any]] = []  # lệnh chờ của người khác
        self.incomes: list[dict[str, Any]] = []
        self.naked = self.naked_run = self.worst_naked = 0.0  # số giây vị thế không có SL che
        self.moves: list[tuple[float, str, Decimal]] = []
        self.on_call: Any = None

    # --- thời gian ------------------------------------------------------------------------------

    def clock(self) -> datetime:
        return T0 + timedelta(seconds=self.t + self.slept)

    def mono(self) -> float:
        return self.t

    def pause(self, s: float) -> None:
        self.pass_time(s)

    def pass_time(self, s: float) -> None:
        self.t += s
        bare = any(q != 0 and not self.covered(sym, q) for sym, q in self.amt.items())
        self.naked += s if bare else 0
        self.naked_run = self.naked_run + s if bare else 0.0
        self.worst_naked = max(self.worst_naked, self.naked_run)

    def covered(self, symbol: str, held: Decimal) -> bool:
        side = "SELL" if held > 0 else "BUY"
        return any(a["symbol"] == symbol and a["algoStatus"] == "NEW" and a["side"] == side
                   and (a["closePosition"] or D(a["quantity"]) >= abs(held)) for a in self.algos)

    def ms(self) -> int:
        return int(self.clock().timestamp() * 1000)

    # --- sàn ------------------------------------------------------------------------------------

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id

    def fill(self, symbol: str, side: str, qty: Decimal, order_id: int) -> Decimal:
        px = self.price[symbol] + (self.slip if side == "BUY" else -self.slip)
        way = D(1) if side == "BUY" else D(-1)
        held = self.amt[symbol]
        pnl = D(0)
        if held * way < 0:
            shut = min(abs(held), qty)
            pnl = shut * (px - self.entry[symbol]) * (1 if held > 0 else -1)
        else:
            self.entry[symbol] = (abs(held) * self.entry.get(symbol, D(0)) + qty * px) \
                / (abs(held) + qty)
        self.amt[symbol] = held + way * qty
        self.moves.append((self.t, symbol, self.amt[symbol]))
        fee = qty * px * FEE
        self.wallet += pnl - fee
        self.trades.append({"id": self._id(), "orderId": order_id, "positionSide": "BOTH",
                            "symbol": symbol, "side": side, "qty": str(qty), "price": str(px),
                            "realizedPnl": str(pnl), "commission": str(fee),
                            "commissionAsset": "USDT", "time": self.ms()})
        if self.amt[symbol] == 0 and self.stop_dies_with_position:
            for a in self.algos:
                if a["symbol"] == symbol and a["closePosition"] and a["algoStatus"] == "NEW":
                    a["algoStatus"] = "EXPIRED"
        return px

    def new_order(self, p: dict[str, str]) -> Any:
        qty, symbol, held = D(p["quantity"]), p["symbol"], self.amt[p["symbol"]]
        assert p["type"] == "MARKET"
        if self.unique_order_ids and any(o["clientOrderId"] == p["newClientOrderId"]
                                         for o in self.orders):
            return bad(-4116)
        reduce = p["reduceOnly"] == "true"
        if reduce:
            if held == 0 or (held > 0) == (p["side"] == "BUY") or (
                    self.stops_block_closing and any(
                        a["symbol"] == symbol and a["algoStatus"] == "NEW" for a in self.algos)):
                return bad(-2022)
            qty = min(qty, abs(held))
        elif qty * self.price[symbol] < 20:
            return bad(-4164)
        done = (qty * self.fill_ratio).quantize(D("0.001"), ROUND_CEILING)
        return self.book(p["newClientOrderId"], symbol, p["side"], done, reduce, asked=qty)

    def book(self, client_id: str, symbol: str, side: str, qty: Decimal, reduce: bool, *,
             asked: Decimal | None = None) -> dict[str, Any]:
        number = self._id()
        px = self.fill(symbol, side, qty, number) if qty else D(0)
        o = {"orderId": number, "clientOrderId": client_id, "symbol": symbol, "side": side,
             "status": "FILLED" if asked in (None, qty) else "EXPIRED",
             "origQty": str(asked or qty), "executedQty": str(qty),
             "avgPrice": str(px) if self.gives_avg_price else "0.00", "reduceOnly": reduce,
             "updateTime": self.ms(), "type": "MARKET"}
        self.orders.append(o)
        return o

    # --- người khác và sàn chen vào ---------------------------------------------------------------

    def by_hand(self, symbol: str, side: str, qty: str) -> None:
        self.book(f"web_{self.next_id}", symbol, side, D(qty), False)

    def go(self, symbol: str, price: str) -> None:
        """Giá chạy tới đây; SL nào chạm thì khớp."""
        self.price[symbol] = D(price)
        for a in self.algos:
            trig, held = D(a["triggerPrice"]), self.amt[symbol]
            if a["symbol"] != symbol or a["algoStatus"] != "NEW" or held == 0 \
                    or not (self.price[symbol] <= trig if a["side"] == "SELL"
                            else self.price[symbol] >= trig):
                continue
            a["algoStatus"] = "FINISHED"
            qty = abs(held) if a["closePosition"] else min(abs(held), D(a["quantity"]))
            o = self.book(f"sl_{a['algoId']}", symbol, a["side"], qty, True)
            a["actualOrderId"], a["fired_at"] = str(o["orderId"]), self.t

    def fund(self, symbol: str, amount: str) -> None:
        """Sàn thu (âm) hoặc trả funding lúc này."""
        self.wallet += D(amount)
        self.incomes.append({"symbol": symbol, "incomeType": "FUNDING_FEE", "income": amount,
                             "asset": "USDT", "time": self.ms(), "info": "FUNDING_FEE",
                             "tranId": self._id(), "tradeId": ""})

    def liquidate(self, symbol: str, name: str = "autoclose-1") -> None:
        held = self.amt[symbol]
        self.book(name, symbol, "SELL" if held > 0 else "BUY", abs(held), True)

    def wipe(self) -> None:
        """Sàn xóa tài khoản demo: vị thế biến mất, không có lần khớp nào."""
        for s in list(self.amt):
            self.amt[s] = D(0)
            self.moves.append((self.t, s, D(0)))
        for a in self.algos:
            if a["algoStatus"] == "NEW":
                a["algoStatus"] = "EXPIRED"

    def new_algo(self, p: dict[str, str]) -> Any:
        assert (p["type"], p["workingType"], p["priceProtect"]) == (
            "STOP_MARKET", "MARK_PRICE", "false")
        whole, px, trig = "closePosition" in p, self.price[p["symbol"]], D(p["triggerPrice"])
        if any(a["clientAlgoId"] == p["clientAlgoId"] for a in self.algos):
            return bad(-4116)
        if self.stop_needs_position and self.amt[p["symbol"]] == 0:
            return bad(-4509)
        if (trig >= px) if p["side"] == "SELL" else (trig <= px):
            return bad(-2021)
        if whole and self.one_close_all and any(
                a["closePosition"] and a["algoStatus"] == "NEW" and a["symbol"] == p["symbol"]
                for a in self.algos):
            return bad(-4130)
        a = {"algoId": self._id(), "clientAlgoId": p["clientAlgoId"], "algoType": "CONDITIONAL",
             "orderType": "STOP_MARKET", "symbol": p["symbol"], "side": p["side"],
             "algoStatus": "NEW", "triggerPrice": p["triggerPrice"], "closePosition": whole,
             "reduceOnly": True, "quantity": p.get("quantity", "0"), "workingType": "MARK_PRICE",
             "priceProtect": False, "createTime": self.ms(), "updateTime": self.ms(),
             "actualOrderId": ""}
        self.algos.append(a)
        return a

    def shown(self, symbol: str) -> Decimal:
        seen = [q for t, s, q in self.moves if s == symbol and t <= self.t - self.position_lag]
        return seen[-1] if seen else D(0)

    def act(self, method: str, path: str, p: dict[str, str]) -> Any:
        sym = p.get("symbol", "")
        if "timestamp" in p and not (
                self.ms() - int(p["recvWindow"]) <= int(p["timestamp"]) <= self.ms() + 1000):
            return bad(-1021)
        if (method, path) == ("POST", "/fapi/v1/order"):
            return self.new_order(p)
        if (method, path) == ("POST", "/fapi/v1/algoOrder"):
            return self.new_algo(p)
        if (method, path) == ("DELETE", "/fapi/v1/algoOrder"):
            for a in self.algos:
                if a["clientAlgoId"] == p["clientAlgoId"] and a["algoStatus"] == "NEW":
                    a["algoStatus"] = "CANCELED"
                    return {"algoId": a["algoId"], "clientAlgoId": a["clientAlgoId"],
                            "code": "200", "msg": "success"}
            return bad(-2011)
        if (method, path) == ("POST", "/fapi/v1/marginType"):
            if self.margin["marginType"] == p["marginType"]:
                return bad(-4046)
            self.margin["marginType"] = p["marginType"]
            return {"code": 200, "msg": "success"}
        if (method, path) == ("POST", "/fapi/v1/leverage"):
            self.margin["leverage"] = int(p["leverage"])
            return {"leverage": int(p["leverage"]), "symbol": sym, "maxNotionalValue": "1000000"}
        assert method == "GET", (method, path)
        if path == "/fapi/v1/order":
            found = [o for o in self.orders if o["symbol"] == sym and (
                str(o["orderId"]) == p["orderId"] if "orderId" in p
                else o["clientOrderId"] == p["origClientOrderId"])]
            if found and "orderId" in p and self.ms() - found[-1]["updateTime"] \
                    < self.order_lag * 1000:
                return bad(-2013)
            return found[-1] if found else bad(-2013)
        if path == "/fapi/v1/algoOrder":
            found = [a for a in self.algos if a["clientAlgoId"] == p["clientAlgoId"]]
            if found and self.t - found[-1].get("fired_at", -1e9) < self.fired_lag:
                return bad(-2013) if self.fired_shown is None else (
                    found[-1] | {"algoStatus": self.fired_shown, "actualOrderId": ""})
            return found[-1] if found else bad(-2013)
        return {
            "/fapi/v1/time": lambda: {"serverTime": self.ms()},
            "/fapi/v1/exchangeInfo": lambda: self.info,
            "/fapi/v1/accountConfig": lambda: self.config,
            "/fapi/v3/account": lambda: {"assets": [
                {"asset": "BNB", "walletBalance": "1"},
                {"asset": "USDT", "walletBalance": str(self.wallet)}], "positions": []},
            "/fapi/v3/positionRisk": lambda: [
                {"symbol": s, "positionAmt": str(self.shown(s)), "markPrice": str(self.price[s]),
                 "entryPrice": str(self.entry.get(s, 0)), "liquidationPrice": "1400",
                 "isolatedWallet": "3.1", "unRealizedProfit": "0.5"}
                for s in self.price if self.shown(s) != 0],
            "/fapi/v1/openOrders": lambda: [o for o in self.limits if o["symbol"] == sym],
            "/fapi/v1/openAlgoOrders": lambda: [a for a in self.algos if a["symbol"] == sym
                                                and a["algoStatus"] == "NEW"],
            "/fapi/v1/premiumIndex": lambda: {"symbol": sym, "markPrice": str(self.price[sym])},
            "/fapi/v1/symbolConfig": lambda: [{"symbol": sym} | self.margin],
            "/fapi/v1/income": lambda: [
                r for r in self.incomes if int(p["startTime"]) <= r["time"] <= int(p["endTime"])],
            "/fapi/v1/userTrades": lambda: [
                r for r in self.trades if r["symbol"] == sym
                and int(p["startTime"]) <= r["time"] <= int(p["endTime"])
                and r["time"] <= self.ms() - self.fills_lag * 1000],
        }[path]()

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert (req.url.scheme, req.url.host) == ("https", "demo-fapi.binance.com")
        method, path, p = req.method, req.url.path, dict(req.url.params)
        self.calls.append((method, path, p))
        self.pass_time(self.latency)
        if self.on_call is not None:
            self.on_call(method, path, p)
        todo = self.fault[method, path]
        kind, arg = (todo.pop(0) or (None, None)) if todo else (None, None)
        if kind == "drop":
            raise arg
        if kind == "answer":
            return arg
        out = self.act(method, path, p)
        if kind == "lost":
            if isinstance(arg, Exception):
                raise arg
            return arg
        return out if isinstance(out, httpx.Response) else httpx.Response(200, json=out)

    # --- cho test -------------------------------------------------------------------------------

    @property
    def flat(self) -> bool:
        return all(q == 0 for q in self.amt.values()) \
            and not [a for a in self.algos if a["algoStatus"] == "NEW"]

    def sent(self, method: str, path: str) -> list[dict[str, str]]:
        return [p for m, x, p in self.calls if (m, x) == (method, path)]
