"""Sàn giả cho test tài khoản (MAN-03): trả đúng dạng phản hồi trong thư viện chính thức của Binance
(``test_account_api.py``, ``test_trade_api.py`` của binance-connector-python, đọc 2026-12-23)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from binance_gateway.client import BinanceReadClient
from binance_gateway.clock import ServerClock
from binance_gateway.ratelimit import RateGuard

from crypto_trading.account.feed import AccountFeed
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.secrets import Secret
from crypto_trading.config.binance import BinanceCredentials

T0 = datetime(2026, 12, 23, 16, 0, tzinfo=UTC)
KEYS = BinanceCredentials(Secret("account_api_key", "K" * 64),
                          Secret("account_api_secret", "S" * 64))
GOOD_KEY = {"ipRestrict": True, "enableReading": True, "enableFutures": False,
            "enableWithdrawals": False, "enableInternalTransfer": False,
            "permitsUniversalTransfer": False, "enableSpotAndMarginTrading": False,
            "enableMargin": False, "enableVanillaOptions": False,
            "enablePortfolioMarginTrading": False}


def risk(symbol="ETHUSDT", amt="0.364", side="BOTH", **over: Any) -> dict[str, Any]:
    return {"symbol": symbol, "positionSide": side, "positionAmt": amt, "entryPrice": "1550.0",
            "breakEvenPrice": "1550.775", "markPrice": "1540.00000000",
            "unRealizedProfit": "-3.64000000", "liquidationPrice": "1469.75",
            "isolatedMargin": "27.71", "notional": "560.56", "marginAsset": "USDT",
            "isolatedWallet": "31.35", "initialMargin": "31.14", "maintMargin": "2.24",
            "positionInitialMargin": "31.14", "openOrderInitialMargin": "0", "adl": 1,
            "bidNotional": "0", "askNotional": "0", "updateTime": 1766505600000} | over


def algo(order_type="STOP_MARKET", trigger="1500.00", symbol="ETHUSDT", side="SELL",
         **over: Any) -> dict[str, Any]:
    return {"algoId": 2146760, "clientAlgoId": "abc", "algoType": "CONDITIONAL",
            "orderType": order_type, "symbol": symbol, "side": side, "positionSide": "BOTH",
            "timeInForce": "GTC", "quantity": "0.364", "algoStatus": "NEW", "actualOrderId": "",
            "actualPrice": "0.00", "triggerPrice": trigger, "price": "0.00",
            "icebergQuantity": None, "selfTradePreventionMode": "EXPIRE_MAKER",
            "workingType": "CONTRACT_PRICE", "priceMatch": "NONE", "closePosition": False,
            "priceProtect": False, "reduceOnly": True, "createTime": 1766505600000,
            "updateTime": 1766505600000, "triggerTime": 0, "goodTillDate": 0} | over


def order(order_type="LIMIT", symbol="ETHUSDT", side="BUY", **over: Any) -> dict[str, Any]:
    return {"avgPrice": "0.00", "clientOrderId": "abc", "cumQuote": "0", "executedQty": "0",
            "orderId": 1917641, "origQty": "0.100", "origType": order_type, "price": "1520",
            "reduceOnly": False, "side": side, "positionSide": "BOTH", "status": "NEW",
            "stopPrice": "0", "closePosition": False, "symbol": symbol, "time": 1766505600000,
            "timeInForce": "GTC", "type": order_type, "updateTime": 1766505600000,
            "workingType": "CONTRACT_PRICE", "priceProtect": False} | over


def income(amount: str, kind: str, at: datetime, **over: Any) -> dict[str, Any]:
    """Một dòng lịch sử số dư, dạng gọi thật trên Testnet 2026-12-24."""
    trade = kind in ("REALIZED_PNL", "COMMISSION")
    moved = kind in ("TRANSFER", "INTERNAL_TRANSFER")
    return {"symbol": "" if moved else "ETHUSDT", "incomeType": kind, "income": amount,
            "asset": "USDT", "time": int(at.timestamp() * 1000),
            "info": "700100" if trade else kind, "tranId": 90031573254458,
            "tradeId": "700100" if trade else ""} | over


def recorded_short() -> dict[str, Any]:
    """Vị thế BTCUSDT thật trên Testnet, 23:32 ngày 23/12/2026 (tiền thử), chép nguyên."""
    return risk("BTCUSDT", "-0.8306", entryPrice="46819.31194317",
                breakEvenPrice="46800.58421839634", markPrice="46826.52244565",
                unRealizedProfit="-5.98904335", liquidationPrice="51305.42385741",
                isolatedMargin="3890.63265284", notional="-38894.10954335",
                isolatedWallet="3896.62169619", initialMargin="3889.41095434",
                maintMargin="155.57643817", positionInitialMargin="3889.41095434")


def recorded_exit(order_type: str, trigger: str) -> dict[str, Any]:
    """SL hoặc TP đặt từ trang Binance: có ``quantity``, ``closePosition`` là ``False``."""
    return algo(order_type, trigger, "BTCUSDT", "BUY", quantity="0.8306", timeInForce="GTE_GTC",
                actualQty="0.0", price="0.0", selfTradePreventionMode="NONE", isActivated=False)


class Exchange:
    """Trạng thái tài khoản giả; ``answers[đường]`` ghi đè (hàm hoặc ``httpx.Response``)."""

    def __init__(self) -> None:
        self.now = T0
        self.assets = [{"asset": "USDT", "walletBalance": "1000.00000000",
                        "availableBalance": "968.65000000", "unrealizedProfit": "-3.64000000"}]
        self.used_margin: str | None = None
        self.config = {"feeTier": 0, "canTrade": True, "canDeposit": True, "canWithdraw": True,
                       "dualSidePosition": False, "updateTime": 0, "multiAssetsMargin": False,
                       "tradeGroupId": -1}
        self.risks: list[dict[str, Any]] = []
        self.account_positions: list[dict[str, Any]] | None = None  # None = khớp ``risks``
        self.margin = {"marginType": "ISOLATED", "isAutoAddMargin": False, "leverage": 18,
                       "maxNotionalValue": "1000000"}
        self.algos: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.key: Any = dict(GOOD_KEY)
        self.rate = "0.00010000"  # funding dự kiến, mọi cặp
        self.funding_due: datetime | int = T0 + timedelta(hours=8)
        self.incomes: list[dict[str, Any]] = []
        self.prices: dict[str, str] = {}  # giá đánh dấu theo cặp; không có thì 1.540
        self.trades: list[dict[str, Any]] = []
        self.last_id = 573000000
        self.old_algos: list[dict[str, Any]] = []
        self.answers: dict[str, Any] = {}
        self.calls: list[str] = []
        self.guards: list[RateGuard] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "GET"
        path = req.url.path
        self.calls.append(path)
        if (a := self.answers.get(path)) is not None:
            if callable(a):
                a = a()
            if isinstance(a, Exception):
                raise a
            if a is not None:
                return a
        symbol = req.url.params.get("symbol")
        span = int(req.url.params.get("endTime", 0)) - int(req.url.params.get("startTime", 0))
        if path in ("/fapi/v1/userTrades", "/fapi/v1/allAlgoOrders") and span > 7 * 24 * 3600_000:
            return httpx.Response(400, json={"code": -4165, "msg": "Invalid time interval."})

        def between(rows: list[dict[str, Any]], at: str) -> list[dict[str, Any]]:
            return [r for r in rows if r["symbol"] == symbol
                    and int(req.url.params["startTime"]) <= r[at] <= int(req.url.params["endTime"])]
        used = self.used_margin or ("31.14" if self.risks else "0.00000000")
        body = {
            "/fapi/v1/time": lambda: {"serverTime": int(self.now.timestamp() * 1000)},
            "/sapi/v1/account/apiRestrictions": lambda: self.key,
            "/fapi/v1/accountConfig": lambda: self.config,
            "/fapi/v3/account": lambda: {
                "totalPositionInitialMargin": used, "assets": self.assets,
                "positions": [{k: r[k] for k in ("symbol", "positionSide", "positionAmt")}
                              for r in self.risks] if self.account_positions is None
                else self.account_positions},
            "/fapi/v3/positionRisk": lambda: self.risks,
            "/fapi/v1/symbolConfig": lambda: [{"symbol": symbol} | self.margin],
            "/fapi/v1/openAlgoOrders": lambda: [o for o in self.algos if o["symbol"] == symbol],
            # Dạng phản hồi: gọi thật 2026-12-23.
            "/fapi/v1/premiumIndex": lambda: {
                "symbol": symbol, "markPrice": self.prices.get(symbol, "1540.00000000"),
                "indexPrice": "1540.10000000",
                "estimatedSettlePrice": "1540.2", "lastFundingRate": self.rate,
                "interestRate": "0.00010000", "nextFundingTime": self.funding_due
                if isinstance(self.funding_due, int) else int(self.funding_due.timestamp() * 1000),
                "time": int(self.now.timestamp() * 1000)},
            # Gọi thật 2026-12-24: tăng dần theo giờ, lấy cả hai đầu, cắt ở ``limit``.
            "/fapi/v1/income": lambda: [
                r for r in sorted(self.incomes, key=lambda r: r["time"])
                if int(req.url.params["startTime"]) <= r["time"] <= int(req.url.params["endTime"])
            ][:int(req.url.params["limit"])],
            # Gọi thật 2026-12-24: lần khớp cũ → mới; SL, TP theo lần đổi cuối, mới → cũ.
            "/fapi/v1/userTrades": lambda: sorted(
                between(self.trades, "time"), key=lambda r: (r["time"], r["id"])
            )[:int(req.url.params["limit"])],
            "/fapi/v1/allAlgoOrders": lambda: sorted(
                between(self.old_algos, "updateTime"),
                key=lambda r: (-r["updateTime"], -r["algoId"])
            )[:int(req.url.params["limit"])],
            "/fapi/v1/openOrders": lambda: [o for o in self.orders if o["symbol"] == symbol],
        }[path]()
        return httpx.Response(200, json=body)

    def pay(self, amount: str, kind: str = "REALIZED_PNL", *, asset: str = "USDT",
            at: datetime | None = None, wallet: bool = True, row: bool = True, **over: Any) -> None:
        """Số dư đổi và sàn ghi một dòng. ``wallet`` / ``row`` = ``False``: thiếu một trong hai."""
        if row:
            self.incomes.append(income(amount, kind, at or self.now, asset=asset,
                                       tranId=9000 + len(self.incomes)) | over)
        if wallet:
            found = next((a for a in self.assets if a["asset"] == asset), None)
            if found is None:
                found = {"asset": asset, "walletBalance": "0", "availableBalance": "0",
                         "unrealizedProfit": "0"}
                self.assets.append(found)
            found["walletBalance"] = str(Decimal(found["walletBalance"]) + Decimal(amount))

    def deal(self, amt: str, price: str, symbol: str = "ETHUSDT", *, side: str = "BOTH",
             fee: str = "0.0005", fee_asset: str = "USDT", order_id: int | None = None,
             row: bool = True, **over: Any) -> int:
        """Một lần khớp như sàn thật: đổi vị thế, tính lãi lỗ theo giá vào trung bình, trừ phí, ghi
        các dòng lịch sử. ``amt`` > 0 là mua. Trả mã lần khớp."""
        q, p = Decimal(amt), Decimal(price)
        old = next((r for r in self.risks if (r["symbol"], r["positionSide"]) == (symbol, side)),
                   None)
        have = Decimal(old["positionAmt"]) if old else Decimal(0)
        mean = Decimal(old["entryPrice"]) if old else Decimal(0)
        out = min(abs(q), abs(have)) if have * q < 0 else Decimal(0)
        pnl = ((p - mean) * out * (1 if have > 0 else -1)).quantize(Decimal("0.00000001"))
        left = have + q
        if have * q >= 0:
            mean = (mean * abs(have) + p * abs(q)) / abs(left)
        elif abs(q) > abs(have):
            mean = p
        if old:
            self.risks.remove(old)
        if left:
            self.risks.append(risk(symbol, str(left), side, entryPrice=f"{mean:.11f}",
                                   notional=str(left * p), markPrice=str(p),
                                   liquidationPrice=str(p * (2 if left < 0 else 1) / 2),
                                   isolatedMargin="27.71"))
        self.last_id += 1
        n = self.last_id
        paid = (abs(q) * p * Decimal(fee)).quantize(Decimal("0.00000001"))
        self.trades.append({
            "symbol": symbol, "id": n, "orderId": order_id or 28000000000 + n, "pair": symbol,
            "side": "BUY" if q > 0 else "SELL", "price": price, "qty": str(abs(q)),
            "realizedPnl": f"{pnl:f}" if pnl else "0", "quoteQty": str(abs(q) * p),
            "commission": f"{paid:f}", "commissionAsset": fee_asset,
            "time": int(self.now.timestamp() * 1000), "buyer": q > 0, "maker": False,
            "positionSide": side, "baseQty": "0", "marginAsset": "USDT"} | over)
        if paid:
            self.pay(f"{-paid:f}", "COMMISSION", asset=fee_asset, symbol=symbol, tradeId=str(n),
                     row=row)
        if pnl:
            self.pay(f"{pnl:f}", symbol=symbol, tradeId=str(n), row=row)
        return n

    def stop_hit(self, trigger: str, amt: str, price: str, symbol: str = "ETHUSDT",
                 **over: Any) -> int:
        """SL chạm và khớp ngay ở ``price``."""
        n = len(self.old_algos)
        self.deal(amt, price, symbol, order_id=29000000000 + n)
        ms = int(self.now.timestamp() * 1000)
        self.old_algos.append(algo(
            "STOP_MARKET", trigger, symbol, "BUY" if Decimal(amt) > 0 else "SELL",
            algoId=1000000341000000 + n, algoStatus="FINISHED", actualOrderId=str(29000000000 + n),
            actualPrice=price, createTime=ms - 60000, triggerTime=ms, updateTime=ms + 14) | over)
        return n

    def clock(self) -> datetime:
        return self.now

    def later(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

    def feed(self, env: BinanceEnv = BinanceEnv.TESTNET, store: Any = None,
             trades: Any = None) -> AccountFeed:
        sc = ServerClock(self.clock)

        def client(url: str) -> BinanceReadClient:
            self.guards.append(RateGuard(self.clock))
            return BinanceReadClient(url, guard=self.guards[-1], server_clock=sc,
                                     clock=self.clock, transport=httpx.MockTransport(self))

        sapi = client("https://api.binance.com") if env is BinanceEnv.MAINNET else None
        return AccountFeed(env, KEYS, client("https://fapi.binance.com"), sapi, clock=self.clock,
                           pause=self.later, store=store, trades=trades)
