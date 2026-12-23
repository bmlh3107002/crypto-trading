"""Quét log container tìm bí mật (0-C11, OPS-05). Chỉ dùng thư viện chuẩn.

    python3 ops/scripts/scan_logs.py --secrets bi-mat.txt backend.log db.log ...

``bi-mat.txt``: mỗi dòng ``TÊN=giá trị``. Đọc từ file, không qua tham số dòng lệnh (lộ trong danh
sách tiến trình). Chỉ in **tên** bí mật + file + số dòng, không bao giờ in giá trị hay nội dung.

Thoát 0 = sạch; 1 = có bí mật trong log; 2 = không quét được (log rỗng, thiếu file, danh sách bí
mật rỗng hoặc quá ngắn). Không quét được **không** phải là sạch.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

MIN_LEN = 8
PART = 16  # bí mật dài: lộ 16 ký tự đầu hoặc cuối cũng tính là lộ

#: Dạng của bí mật, kể cả giá trị không có trong danh sách. Giá trị đã che là ``***``: không khớp.
SHAPES = {
    "cookie phiên": re.compile(r"__Host-ct_(?:session|csrf)=[A-Za-z0-9_-]{8,}"),
    "chuỗi băm mật khẩu": re.compile(r"scrypt:[0-9]"),
    "token Telegram": re.compile(r"(?<!\d)\d{6,12}(?::|%3[Aa])[A-Za-z0-9_-]{30,}"),
    "chữ ký Binance": re.compile(r"(?i)signature=[0-9a-f]{64}"),
    "khóa Binance trong header": re.compile(r"(?i)x-mbx-apikey[\"']?\s*[:=]\s*[\"']?[a-z0-9]{8,}"),
    "mật khẩu trong địa chỉ DB": re.compile(
        r"(?i)postgres(?:ql)?(?:\+\w+)?://[^:/\s@]+:[^*@\s][^@\s]*@"),
}


class CannotScan(Exception):
    pass


def load_secrets(path: Path) -> dict[str, set[str]]:
    """Tên → mọi cách viết phải tìm."""
    out: dict[str, set[str]] = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line:
            continue
        name, eq, value = line.partition("=")
        if not eq or not name or len(value) < MIN_LEN:
            raise CannotScan(f"{path.name} dòng {n}: thiếu tên, hoặc giá trị dưới {MIN_LEN} ký tự")
        forms = {value, quote(value, safe=""), json.dumps(value)[1:-1]}
        if len(value) >= 2 * PART:
            forms |= {value[:PART], value[-PART:]}
        out.setdefault(name, set()).update(forms)
    if not out:
        raise CannotScan(f"{path.name}: không có bí mật nào để tìm")
    return out


def scan(text: str, secrets: dict[str, set[str]]) -> list[tuple[int, str]]:
    """``(số dòng, tên)`` của từng chỗ lộ."""
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        names = [k for k, forms in secrets.items() if any(f in line for f in forms)]
        names += [k for k, shape in SHAPES.items() if shape.search(line)]
        hits += [(n, k) for k in names]
    return hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secrets", type=Path, required=True)
    ap.add_argument("logs", type=Path, nargs="+")
    args = ap.parse_args(argv)
    leaked = False
    try:
        secrets = load_secrets(args.secrets)
        for path in args.logs:
            text = path.read_text(encoding="utf-8", errors="replace")
            if not text.strip():
                raise CannotScan(f"{path.name}: log rỗng, không có gì để quét")
            hits = scan(text, secrets)
            leaked = leaked or bool(hits)
            for n, name in hits:
                print(f"LỖI: {path.name} dòng {n}: lộ {name}", file=sys.stderr)
            if not hits:
                print(f"sạch: {path.name} ({len(text.splitlines())} dòng)")
    except (CannotScan, OSError, UnicodeError) as e:
        why = str(e) if isinstance(e, CannotScan) else type(e).__name__
        print(f"KHÔNG QUÉT ĐƯỢC: {why}", file=sys.stderr)
        return 2
    return 1 if leaked else 0


if __name__ == "__main__":
    raise SystemExit(main())
