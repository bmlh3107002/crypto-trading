"""``ct-account check`` (MAN-03): thử khóa chỉ để xem, in đúng những gì bot đọc được để người dùng
đối chiếu với app Binance. Chỉ đọc; không cần backend, không cần DB, không in khóa.

In thêm số liệu gốc của từng lệnh chờ (không có mã lệnh) và giá thanh lý theo công thức của bot để
so với số của sàn.

``ct-account news`` (ING-11, DEC-18): thử kênh thông báo của Binance bằng chính khóa đó, nghe 40
giây rồi thôi; ``ct-account news 720`` nghe 720 phút. Chỉ nhận, không đọc tài khoản.

Mã thoát: 0 đọc được · 1 không đọc được hoặc khóa có quyền không được phép · 2 cấu hình sai.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import Any, TextIO

import httpx
from binance_gateway import announcements
from binance_gateway.announcements import Announcement, AnnouncementError
from binance_gateway.client import BinanceReadClient
from binance_gateway.clock import ServerClock
from binance_gateway.errors import GatewayError
from binance_gateway.ratelimit import RateGuard

from crypto_trading.account.feed import AccountFeed, AccountStatus
from crypto_trading.common.enums import BinanceEnv
from crypto_trading.common.time import Clock, utcnow
from crypto_trading.config.account import AccountConfig, AccountSetup, load_account
from crypto_trading.config.binance import endpoints_for
from crypto_trading.config.margin_tables import WEB_TABLES
from crypto_trading.contracts.account import AccountPosition, Protection
from crypto_trading.notify.notice import VN
from crypto_trading.ops.logging import configure_logging
from crypto_trading.risk.liquidation import OutOfTable, liquidation_price

RAW_FIELDS = ("algoType", "orderType", "type", "side", "positionSide", "triggerPrice", "stopPrice",
              "price", "quantity", "origQty", "closePosition", "reduceOnly", "priceProtect",
              "algoStatus", "status", "workingType")
COVER = {Protection.FULL: "SL trên sàn che hết", Protection.PARTIAL: "SL chỉ che một phần",
         Protection.NONE: "KHÔNG có SL trên sàn"}


def plain(d: Decimal | None) -> str:
    """Số viết thường: ``Decimal("0.00000000")`` tự in thành ``0E-8``, người đọc không hiểu."""
    if d is None:
        return "không có"
    text = f"{d:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def liquidation_line(p: AccountPosition) -> str:
    if p.margin is None or p.symbol not in WEB_TABLES:
        return (f"sàn {plain(p.liquidation)} "
                "(bot không so được: chỉ có công thức cho BTC, ETH isolated)")
    try:
        ours = liquidation_price(p.side, p.qty, p.entry, p.margin, WEB_TABLES[p.symbol])
    except (OutOfTable, ValueError):
        return f"sàn {plain(p.liquidation)} (bot không tính được)"
    if ours is None or p.liquidation is None:
        return f"bot tính {plain(ours)}, sàn {plain(p.liquidation)}"
    gap = abs(ours - p.liquidation) / p.liquidation * 100
    return f"bot tính {ours:.2f}, sàn {plain(p.liquidation)}, lệch {gap:.3f} %"


def run_check(cfg: AccountConfig, out: TextIO, *, transport: httpx.BaseTransport | None = None,
              clock: Clock = utcnow, pause: Callable[[float], Any] = time.sleep) -> int:
    def say(text: str) -> None:
        print(text, file=out)

    if cfg.setup is not AccountSetup.READY or cfg.env is None or cfg.credentials is None:
        say(f"Chưa dùng được cấu hình: {cfg.setup.value} (xem CT_ACCOUNT_* trong .env)")
        return 2
    ep, keys = endpoints_for(cfg.env), cfg.credentials
    sc = ServerClock(clock)

    def client(url: str) -> BinanceReadClient:
        return BinanceReadClient(url, guard=RateGuard(clock), server_clock=sc, clock=clock,
                                 transport=transport)

    fapi = client(ep.futures_rest)
    feed = AccountFeed(cfg.env, keys, fapi, client(ep.sapi_rest) if ep.sapi_rest else None,
                       clock=clock, pause=pause)
    try:
        feed.run_once()
        view = feed.view()
        real = cfg.env is BinanceEnv.MAINNET
        say(f"Tài khoản: {'THẬT (MAINNET)' if real else 'TESTNET, tiền thử'}")
        for w in view.key_warnings:
            say(f"Khóa thừa quyền: {w}")
        if view.status is AccountStatus.KEY_UNSAFE:
            say(f"KHÔNG ĐỌC, khóa có quyền không được phép: {', '.join(view.key_reasons)}")
            return 1
        if (a := view.account) is None:
            say(f"CHƯA ĐỌC ĐƯỢC: {view.problem} ({view.detail})")
            return 1
        if view.status is AccountStatus.EMPTY:
            say("Số dư 0 và không có vị thế. Có thể tài khoản trống, có thể khóa thiếu quyền.")
        say(f"Số dư USDT: {plain(a.wallet)} · dùng được: {plain(a.available)} · "
            f"đang lãi lỗ: {plain(a.unrealized)}")
        for b in a.other_assets:
            say(f"Tài sản khác: {plain(b.wallet)} {b.asset}")
        say(f"Chế độ: {'HAI CHIỀU' if a.hedge_mode else 'một chiều'}"
            f"{', NHIỀU LOẠI TÀI SẢN ký quỹ' if a.multi_assets else ''}")
        if not a.positions:
            say("Không có vị thế nào.")
        for p in a.positions:
            say(f"{p.symbol} {p.side.value} {plain(p.qty)} · vào {plain(p.entry)} · "
                f"giá {plain(p.mark)} · x{p.leverage} "
                f"{'isolated' if p.isolated else 'CROSS'} · ký quỹ {plain(p.margin)} · "
                f"lãi lỗ {plain(p.unrealized)} {p.margin_asset}")
            say(f"  Thanh lý: {liquidation_line(p)}")
            say(f"  {COVER[p.protection]} ({plain(p.covered)} / {plain(p.qty)}); "
                f"lệnh chờ khác: {p.other_orders}")
            for name, call in (("SL/TP", fapi.open_algo_orders), ("thường", fapi.open_orders)):
                try:
                    found = call(p.symbol, keys.api_key, keys.api_secret)
                except GatewayError as e:
                    say(f"  sàn trả ({name}): không đọc lại được ({e.code})")
                    continue
                for o in found:
                    raw = " ".join(f"{k}={o[k]}" for k in RAW_FIELDS if k in o)
                    say(f"  sàn trả ({name}): {raw}")
        return 0
    finally:
        feed.stop()


#: Đủ cho hai lần PING (mỗi 25 giây) mà vẫn chưa phải đợi lâu.
LISTEN = 40.0
#: Phút. Sàn ngắt mọi kết nối sau 24 giờ.
LONGEST = 23 * 60


def run_news(cfg: AccountConfig, out: TextIO, *, transport: httpx.BaseTransport | None = None,
             clock: Clock = utcnow, seconds: float = LISTEN,
             listen: Callable[..., announcements.Heard] = announcements.listen) -> int:
    """Nối **đúng một lần**: nối lại nhiều lần có thể bị sàn cấm IP. Thông báo in ra ngay khi nhận:
    nghe nhiều giờ thì xem giữa chừng được."""
    def say(text: str) -> None:
        print(text, file=out, flush=True)

    if cfg.setup is not AccountSetup.READY or cfg.env is None or cfg.credentials is None:
        say(f"Chưa dùng được cấu hình: {cfg.setup.value} (xem CT_ACCOUNT_* trong .env)")
        return 2
    ep, keys, sc, guard = endpoints_for(cfg.env), cfg.credentials, ServerClock(clock), \
        RateGuard(clock)
    if ep.sapi_rest is None:
        say("Sàn thử nghiệm không có kênh thông báo, phải dùng khóa của tài khoản thật.")
        return 2
    seen: list[Announcement] = []
    state = announcements.Heard()

    def at() -> str:
        return f"{clock().astimezone(VN):%H:%M %d/%m}"

    def heard_one(n: Announcement) -> None:
        seen.append(n)
        say(f"{at()} NHẬN ĐƯỢC [{n.catalog_id} {n.catalog}] {n.title}")

    def beat(h: announcements.Heard) -> bool:
        nonlocal state
        state = h
        return True
    http = BinanceReadClient(ep.futures_rest, guard=guard, server_clock=sc, clock=clock,
                             transport=transport)
    try:
        http.sync_time()
        say(f"Đang nghe kênh thông báo của Binance, đợi "
            f"{f'{seconds / 60:.0f} phút' if seconds >= 120 else f'{seconds:.0f} giây'}...")
        heard = listen(ep.sapi_rest.replace("https://", "wss://", 1), keys.api_key,
                       keys.api_secret, clock=sc, guard=guard, seconds=seconds,
                       on_news=heard_one, beat=beat)
    except (AnnouncementError, GatewayError) as e:
        say(f"{at()} ĐANG NGHE THÌ MẤT KẾT NỐI: {e}. Đã nhận {len(seen)} thông báo."
            if state.pongs else f"KHÔNG NGHE ĐƯỢC: {e}")
        for raw in getattr(e, "said", ()):
            say(f"  sàn nói: {raw}")
        return 0 if seen else 1
    finally:
        http.close()
    say(f"Nối được. Sàn đáp lại {heard.pongs} lần hỏi thăm.")
    say("Sàn xác nhận đã đăng ký." if heard.confirmed else "Sàn không gửi lời xác nhận đăng ký.")
    say(f"Thông báo nhận được: {len(seen)} (thường là 0, vì mỗi ngày chỉ có vài thông báo).")
    for raw in heard.other:
        say(f"  tin chưa hiểu: {raw}")
    return 0 if heard.pongs or heard.confirmed or seen else 1


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    minutes = int(args[1]) if len(args) == 2 and args[0] == "news" and args[1].isascii() \
        and args[1].isdigit() else 0
    long = 1 <= minutes <= LONGEST
    if args not in (["check"], ["news"]) and not long:
        print(f"Cách dùng: ct-account check | news [số phút, tới {LONGEST}]", file=sys.stderr)
        return 2
    configure_logging("WARNING", stream=sys.stderr)
    cfg = load_account(os.environ if env is None else env)
    if args == ["check"]:
        return run_check(cfg, sys.stdout)
    return run_news(cfg, sys.stdout, seconds=minutes * 60 if long else LISTEN)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
