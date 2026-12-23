"""Băm và kiểm mật khẩu Dashboard (SEC-01, DEC-07).

- Thuật toán: scrypt (``hashlib.scrypt``, thư viện chuẩn) — không lưu mật khẩu thô ở đâu cả.
- Định dạng chuỗi băm: ``scrypt:<n>:<r>:<p>:<salt base64>:<hash base64>``. Dùng ``:`` (không dùng
  ``$`` như nhiều thư viện): ``$`` bị shell và file ``.env`` của Docker Compose hiểu là biến → chuỗi
  bị cắt âm thầm (lỗi gặp khi chạy thử 2026-12-15).
  Mặc định n = 2^15, r = 8, p = 1, muối 16 byte, khóa 32 byte (đo trên máy dev: ~0,06 s / lần).
- Chuỗi băm đặt trong ``.env`` (``CT_DASHBOARD_PASSWORD_HASH``), sinh bằng lệnh
  ``ct-hash-password``.
- Kiểm: so sánh thời gian hằng (``hmac.compare_digest``). Chuỗi băm hỏng → **không bao giờ khớp**.
- Tham số quá yếu (n < 2^14, muối < 16 byte...) bị từ chối khi nạp cấu hình.
"""

from __future__ import annotations

import base64
import binascii
import getpass
import hashlib
import hmac
import secrets
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import IO

N_DEFAULT = 2**15
N_MIN = 2**14
N_MAX = 2**20
R_DEFAULT = 8
P_DEFAULT = 1
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LEN = 12
MAX_PASSWORD_LEN = 1024  # chặn chuỗi khổng lồ làm tốn CPU


class PasswordHashError(ValueError):
    """Chuỗi băm sai định dạng / tham số quá yếu. Thông điệp không chứa chuỗi băm."""


@dataclass(frozen=True)
class ScryptHash:
    n: int
    r: int
    p: int
    salt: bytes
    key: bytes


def _maxmem(n: int, r: int) -> int:
    return 128 * n * r * 2 + 1024 * 1024


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=_maxmem(n, r), dklen=KEY_BYTES)


def hash_password(password: str, *, n: int = N_DEFAULT, salt: bytes | None = None) -> str:
    if not isinstance(password, str) or not MIN_PASSWORD_LEN <= len(password) <= MAX_PASSWORD_LEN:
        raise ValueError(f"mật khẩu phải dài {MIN_PASSWORD_LEN}–{MAX_PASSWORD_LEN} ký tự")
    salt = salt if salt is not None else secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, n, R_DEFAULT, P_DEFAULT)
    b = base64.b64encode
    return f"scrypt:{n}:{R_DEFAULT}:{P_DEFAULT}:{b(salt).decode()}:{b(key).decode()}"


def parse_hash(encoded: str) -> ScryptHash:
    if not isinstance(encoded, str):
        raise PasswordHashError("chuỗi băm phải là chuỗi")
    parts = encoded.split(":")
    if len(parts) != 6 or parts[0] != "scrypt":
        raise PasswordHashError("chuỗi băm không đúng định dạng scrypt:n:r:p:salt:hash")
    try:
        n, r, p = (int(x) for x in parts[1:4])
        salt = base64.b64decode(parts[4], validate=True)
        key = base64.b64decode(parts[5], validate=True)
    except (ValueError, binascii.Error):
        raise PasswordHashError("chuỗi băm có phần không đọc được") from None
    if not (N_MIN <= n <= N_MAX and n & (n - 1) == 0):
        raise PasswordHashError(f"n phải là lũy thừa của 2 trong [{N_MIN}, {N_MAX}]")
    if r != R_DEFAULT or not 1 <= p <= 4:
        raise PasswordHashError("r phải là 8, p trong [1, 4]")
    if len(salt) < SALT_BYTES or len(key) != KEY_BYTES:
        raise PasswordHashError("muối hoặc độ dài khóa không hợp lệ")
    return ScryptHash(n, r, p, salt, key)


def verify_password(password: object, h: ScryptHash) -> bool:
    if not isinstance(password, str) or not 1 <= len(password) <= MAX_PASSWORD_LEN:
        # Vẫn chạy scrypt một lần để thời gian phản hồi không lộ "sai định dạng" hay "sai mật khẩu".
        _derive("x", h.salt, h.n, h.r, h.p)
        return False
    return hmac.compare_digest(_derive(password, h.salt, h.n, h.r, h.p), h.key)


def main(argv: Sequence[str] | None = None, *,
         ask: Callable[[str], str] = getpass.getpass, stdin: IO[bytes] | None = None) -> int:
    """``ct-hash-password``: hỏi mật khẩu 2 lần (không hiện trên màn hình), in chuỗi băm để dán vào
    ``.env``. Không bao giờ in mật khẩu.

    ``ct-hash-password --stdin``: đọc **một dòng** UTF-8 từ stdin (script cài đặt Windows đã tự hỏi
    2 lần), in **chỉ chuỗi băm**. Mật khẩu không đi qua tham số dòng lệnh hay biến môi trường.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--stdin"]:
        raw = (stdin or sys.stdin.buffer).readline(4096)
        try:
            # utf-8-sig: PowerShell 5.1 có thể chèn BOM vào đầu stdin. Để lọt thì BOM thành một
            # phần của mật khẩu: băm vẫn "thành công" nhưng không bao giờ đăng nhập được.
            pw = raw.decode("utf-8-sig").rstrip("\r\n")
        except UnicodeDecodeError:
            print("Mật khẩu phải là UTF-8.", file=sys.stderr)
            return 1
        try:
            print(hash_password(pw))
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 1
        return 0
    if args:
        print("Dùng: ct-hash-password [--stdin]", file=sys.stderr)
        return 2
    pw = ask("Mật khẩu Dashboard (≥ 12 ký tự): ")
    if pw != ask("Nhập lại: "):
        print("Hai lần nhập không khớp.", file=sys.stderr)
        return 1
    try:
        h = hash_password(pw)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"CT_DASHBOARD_PASSWORD_HASH={h}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
