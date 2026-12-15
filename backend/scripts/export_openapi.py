"""Xuất OpenAPI từ code (Pydantic là nguồn sự thật) → ``contracts/openapi.json`` (CORE-02).

    uv run python scripts/export_openapi.py          # ghi file
    uv run python scripts/export_openapi.py --check  # CI: lệch → mã thoát 1

App thật tắt ``/openapi.json`` (không lộ cấu trúc API ra ngoài); script dựng app với cấu hình giả
chỉ để lấy schema, không chạm DB.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import create_engine

from crypto_trading.api.app import create_app
from crypto_trading.config.auth import AuthConfig
from crypto_trading.security.password import hash_password, parse_hash
from crypto_trading.storage.repository import SqlRepository

OUT = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"


def build() -> str:
    cfg = AuthConfig(public_url="http://localhost:8090",
                     password_hash=parse_hash(hash_password("chi-de-xuat-schema", n=2**14)))
    app = create_app(SqlRepository(create_engine("sqlite://")), cfg, binance_env="TESTNET")
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    text = build()
    if "--check" in argv:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            print("contracts/openapi.json lệch với code — chạy scripts/export_openapi.py",
                  file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"Đã ghi {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
