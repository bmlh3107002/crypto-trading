"""``ct-market sync --env MAINNET|TESTNET [--days N]``: nạp / nạp tiếp / vá nến BTC + ETH.
``ct-market verify --env MAINNET|TESTNET``: so mọi nến đã lưu với sàn, chỉ đọc
(``candle_verify``).

Dùng endpoint công khai, **không cần và không đọc khóa API**. ``--env`` bắt buộc (không mặc định).
418 → HALT như mọi client Binance khác. Mã thoát 0 = đủ nến, 1 = lỗi hoặc còn thiếu nến.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import timedelta

from crypto_trading.common.enums import BinanceEnv, Timeframe
from crypto_trading.common.time import utcnow
from crypto_trading.ingestion import candle_verify
from crypto_trading.ingestion.candle_feed import HISTORY, SYMBOLS

DEFAULT_DAYS = HISTORY.days


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    from binance_gateway.client import BinanceReadClient
    from binance_gateway.clock import ServerClock
    from binance_gateway.errors import GatewayError

    from crypto_trading.api.app import SAFETY_POLICY
    from crypto_trading.config.binance import endpoints_for
    from crypto_trading.ingestion.candle_sync import SyncError, sync_series
    from crypto_trading.ingestion.candles import Series
    from crypto_trading.ops.key_monitor import binance_guard
    from crypto_trading.safety.supervisor import SafetySupervisor
    from crypto_trading.storage.candles import CandleStore
    from crypto_trading.storage.repository import SqlRepository

    ap = argparse.ArgumentParser(prog="ct-market")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("sync")
    sp.add_argument("--env", required=True, choices=[e.value for e in BinanceEnv])
    sp.add_argument("--days", type=int, default=DEFAULT_DAYS)
    sub.add_parser("verify").add_argument("--env", required=True,
                                          choices=[e.value for e in BinanceEnv])
    args = ap.parse_args(argv)
    if args.cmd == "verify":
        return candle_verify.main(["--env", args.env], env)
    if not 1 <= args.days <= 3650:
        print("--days phải trong [1, 3650]", file=sys.stderr)
        return 2
    url = (os.environ if env is None else env).get("CT_DATABASE_URL")
    if not url:
        print("Thiếu CT_DATABASE_URL", file=sys.stderr)
        return 2
    benv = BinanceEnv(args.env)
    repo = SqlRepository.from_url(url)
    store = CandleStore(repo)
    client = BinanceReadClient(endpoints_for(benv).futures_rest, server_clock=ServerClock(utcnow),
                               guard=binance_guard(SafetySupervisor(repo, SAFETY_POLICY)))
    ok = True
    try:
        for symbol in SYMBOLS:
            for tf in Timeframe:
                name = f"{benv.value} {symbol} {tf.value}"
                try:
                    r = sync_series(client, store, Series(benv, symbol, tf),
                                    history=timedelta(days=args.days))
                except (GatewayError, SyncError) as e:
                    print(f"[LỖI ] {name}: {e}")
                    ok = False
                    continue
                ok = ok and r.complete
                print(f"[{'ĐỦ  ' if r.complete else 'THIẾU'}] {name}: mới {r.accepted}, "
                      f"trùng {r.duplicates}, sửa {r.revised}, cách ly {r.quarantined}, "
                      f"khoảng thiếu {len(r.missing)}, nến cuối mở lúc {r.last_open}")
    finally:
        client.close()
        repo.engine.dispose()
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
