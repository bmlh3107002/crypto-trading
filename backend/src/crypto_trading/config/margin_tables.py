"""Bậc ký quỹ chép từ trang công khai của Binance, cho giả lập (GĐ8) và backtest (GĐ6).

Nguồn: https://www.binance.com/en/futures/trading-parameters/perpetual/leverage-margin, đọc
2026-12-23; trang ghi cập nhật lần cuối 2025-08-19. API ``leverageBracket`` cần khóa nên chưa dùng
được; sàn có thể đổi bảng này bất cứ lúc nào.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from crypto_trading.contracts.margin import MarginBracket, MarginTable

READ_ON = date(2026, 12, 23)

# (tới giá trị vị thế, đòn bẩy tối đa, tỉ lệ duy trì %, cum)
_BTC = (
    (300_000, 150, "0.40", 0), (800_000, 100, "0.50", 300), (3_000_000, 75, "0.65", 1_500),
    (12_000_000, 50, "1", 12_000), (70_000_000, 25, "2", 132_000),
    (100_000_000, 20, "2.5", 482_000), (230_000_000, 10, "5", 2_982_000),
    (480_000_000, 5, "10", 14_482_000), (600_000_000, 4, "12.5", 26_482_000),
    (800_000_000, 3, "15", 41_482_000), (1_200_000_000, 2, "25", 121_482_000),
    (1_800_000_000, 1, "50", 421_482_000),
)
_ETH = (
    (300_000, 150, "0.40", 0), (800_000, 100, "0.50", 300), (3_000_000, 75, "0.65", 1_500),
    (12_000_000, 50, "1", 12_000), (50_000_000, 25, "2", 132_000),
    (65_000_000, 20, "2.5", 382_000), (150_000_000, 10, "5", 2_007_000),
    (320_000_000, 5, "10", 9_507_000), (400_000_000, 4, "12.5", 17_507_000),
    (530_000_000, 3, "15", 27_507_000), (800_000_000, 2, "25", 80_507_000),
    (1_200_000_000, 1, "50", 280_507_000),
)


def _table(symbol: str, rows: tuple[tuple[int, int, str, int], ...]) -> MarginTable:
    floors = (0, *(r[0] for r in rows))
    return MarginTable(symbol=symbol, source="BINANCE_WEB", read_on=READ_ON, brackets=tuple(
        MarginBracket(floor=Decimal(f), cap=Decimal(cap), max_leverage=lev,
                      mmr=Decimal(mmr) / 100, cum=Decimal(cum))
        for f, (cap, lev, mmr, cum) in zip(floors, rows, strict=False)))


WEB_TABLES: dict[str, MarginTable] = {
    "BTCUSDT": _table("BTCUSDT", _BTC), "ETHUSDT": _table("ETHUSDT", _ETH)}
