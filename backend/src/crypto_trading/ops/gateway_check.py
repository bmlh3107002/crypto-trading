"""``ct-gateway check`` (BNG-02): kiểm kết nối Binance trên máy người dùng — chỉ đọc.

In: môi trường + URL, lệch giờ với server, weight đã dùng / giới hạn, BTCUSDT + ETHUSDT có đang
``TRADING`` / ``PERPETUAL`` không, kết quả kiểm quyền khóa (SEC-04). Không in bất kỳ bí mật nào.

Mã thoát: 0 đạt hết · 1 có mục không đạt · 2 cấu hình sai (thiếu / sai ``CT_BINANCE_ENV``
hoặc khóa).

Lệnh này chỉ **chẩn đoán**: không ghi DB, không HALT. Khởi động backend mới áp ``enforce`` (HALT khi
khóa có quyền nguy hiểm) — nối ở OPS-01.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import TextIO

import httpx
from binance_gateway.client import BinanceReadClient
from binance_gateway.clock import ServerClock
from binance_gateway.errors import GatewayError
from binance_gateway.ratelimit import RateGuard

from crypto_trading.common.enums import BinanceEnv
from crypto_trading.config.binance import (
    KEY_VAR,
    SECRET_VAR,
    ConfigError,
    endpoints_for,
    load_binance_env,
    load_credentials,
)
from crypto_trading.ops.logging import configure_logging
from crypto_trading.security.api_key_check import KeyCheckStatus, check_api_key

SYMBOLS = ("BTCUSDT", "ETHUSDT")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def run_check(
    env: Mapping[str, str],
    out: TextIO,
    *,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[[], datetime] = _utcnow,
) -> int:
    def say(ok: bool | None, text: str) -> None:
        mark = {True: "ĐẠT ", False: "LỖI ", None: "--  "}[ok]
        print(f"[{mark}] {text}", file=out)

    try:
        benv = load_binance_env(env)
        ep = endpoints_for(benv)
        creds = None
        if benv is BinanceEnv.MAINNET or env.get(KEY_VAR) or env.get(SECRET_VAR):
            creds = load_credentials(env)
    except ConfigError as e:
        say(False, f"Cấu hình: {e}")
        return 2

    say(None, f"Môi trường: {benv.value} — REST {ep.futures_rest}")
    all_ok = True
    sc = ServerClock(clock)
    fapi = BinanceReadClient(ep.futures_rest, guard=RateGuard(clock), server_clock=sc,
                             clock=clock, transport=transport)
    try:
        try:
            fapi.sync_time()
        except GatewayError as e:
            say(False, f"Giờ server: không đo được ({e.code})")
            all_ok = False
        else:
            st = sc.status()
            if sc.sample is not None:
                say(st == "OK", f"Lệch giờ với server: {sc.sample.offset_ms} ms "
                                f"(khứ hồi {sc.sample.rtt_ms} ms) — {st}")
            else:
                say(False, f"Giờ server: {st}")
            all_ok &= st == "OK"

        try:
            info = fapi.exchange_info()
        except GatewayError as e:
            say(False, f"exchangeInfo: không đọc được ({e.code})")
            all_ok = False
        else:
            g = fapi.guard
            say(None, f"Weight đã dùng: {g.used_1m}/{g.limit_1m} mỗi phút")
            by_symbol = {s.get("symbol"): s for s in info["symbols"] if isinstance(s, dict)}
            for sym in SYMBOLS:
                s = by_symbol.get(sym)
                if s is None:
                    say(False, f"{sym}: không có trong exchangeInfo")
                    all_ok = False
                    continue
                ok = s.get("status") == "TRADING" and s.get("contractType") == "PERPETUAL"
                say(ok, f"{sym}: status={s.get('status')} contractType={s.get('contractType')}")
                all_ok &= ok
    finally:
        fapi.close()

    if benv is BinanceEnv.TESTNET:
        say(None, "Kiểm quyền khóa: không áp dụng trên TESTNET (không có /sapi)")
        return 0 if all_ok else 1

    sapi = BinanceReadClient(ep.sapi_rest or "", guard=RateGuard(clock), server_clock=sc,
                             clock=clock, transport=transport)
    try:
        result = check_api_key(benv, sapi, creds)
    finally:
        sapi.close()
    ok = result.status is KeyCheckStatus.OK
    detail = ", ".join(result.reasons) or "không có vấn đề"
    say(ok, f"Kiểm quyền khóa: {result.status.value} ({detail})")
    for w in result.warnings:
        say(None, f"Cảnh báo quyền không cần thiết: {w}")
    if result.status is KeyCheckStatus.FAILED:
        say(False, "Khóa có quyền nguy hiểm — backend sẽ HALT khi khởi động. Sửa trên Binance: "
                   "tắt rút tiền / chuyển nội bộ, bật giới hạn IP.")
    return 0 if all_ok and ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["check"]:
        print("Cách dùng: ct-gateway check", file=sys.stderr)
        return 2
    configure_logging("WARNING", stream=sys.stderr)
    return run_check(os.environ, sys.stdout)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
