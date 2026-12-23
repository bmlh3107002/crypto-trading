"""Kiểm thử đầu-cuối qua nginx (OPS-05). Chỉ dùng thư viện chuẩn. Không in mật khẩu / cookie.

    python3 ops/scripts/e2e_smoke.py --base http://localhost:8090 [--expect-safety PAUSED]

Mật khẩu Dashboard đọc từ biến môi trường ``CT_E2E_PASSWORD`` (không qua tham số dòng lệnh: lộ
trong danh sách tiến trình). Có ``CT_E2E_COOKIES_OUT`` thì ghi thêm giá trị cookie đã nhận vào
file đó, để ``scan_logs.py`` tìm đúng giá trị ấy trong log. Cookie phiên là ``__Host-`` +
``Secure``: thư viện chuẩn không gửi lại cookie Secure qua http, nên tự quản lý header ``Cookie``.

Các bước:
1. ``/api/health`` 200; ``/api/status`` chưa đăng nhập 401; Host lạ 400; POST khác origin 403.
2. Sai mật khẩu 401; đúng 200 (cookie HttpOnly + Secure + SameSite=Strict).
3. Trạng thái: TESTNET, mode PAPER, Safety đúng ``--expect-safety``.
4. (``--kill-switch``) HALT → HALTED; mở lại không nhập lại mật khẩu → 403; nhập lại + mở lại
   → ACTIVE; PAUSE → PAUSED.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.cookies: dict[str, str] = {}

    def call(self, method: str, path: str, body: object | None = None, *,
             origin: str | None = None, host: str | None = None) -> tuple[int, object, list[str]]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Origin", origin if origin is not None else self.base)
        if host:
            req.add_header("Host", host)
        if self.cookies:
            req.add_header("Cookie", "; ".join(f"{k}={v}" for k, v in self.cookies.items()))
        try:
            resp = urllib.request.urlopen(req, timeout=15)
            status, raw, headers = resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            status, raw, headers = e.code, e.read(), e.headers
        set_cookies = headers.get_all("Set-Cookie") or []
        for sc in set_cookies:
            name, _, rest = sc.partition("=")
            value = rest.split(";", 1)[0]
            if value:
                self.cookies[name.strip()] = value
                out = os.environ.get("CT_E2E_COOKIES_OUT")
                if out and value != '""':  # '""' = lệnh xóa cookie lúc đăng xuất
                    with open(out, "a", encoding="utf-8") as f:
                        f.write(f"giá trị cookie {name.strip()}={value}\n")
            else:
                self.cookies.pop(name.strip(), None)
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = None
        return status, payload, set_cookies


def check(cond: bool, what: str) -> None:
    if not cond:
        print(f"LỖI: {what}", file=sys.stderr)
        raise SystemExit(1)
    print(f"đạt: {what}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8090")
    ap.add_argument("--expect-safety", default="PAUSED")
    ap.add_argument("--kill-switch", action="store_true")
    args = ap.parse_args()
    password = os.environ.get("CT_E2E_PASSWORD") or ""
    check(len(password) >= 12, "có CT_E2E_PASSWORD")

    c = Client(args.base)
    st, body, _ = c.call("GET", "/api/health")
    check(st == 200 and body == {"status": "ok"}, "health 200")
    st, _, _ = c.call("GET", "/api/status")
    check(st == 401, "status chưa đăng nhập → 401")
    st, _, _ = c.call("GET", "/api/health", host="evil.example")
    check(st == 400, "Host lạ → 400")
    st, _, _ = c.call("POST", "/api/auth/login", {"password": password},
                      origin="https://evil.example")
    check(st == 403, "đăng nhập từ origin lạ → 403")
    st, _, _ = c.call("POST", "/api/auth/login", {"password": "sai-mat-khau-hoan-toan"})
    check(st == 401 and not c.cookies, "sai mật khẩu → 401, không có cookie")
    st, _, set_cookies = c.call("POST", "/api/auth/login", {"password": password})
    session = [s for s in set_cookies if s.startswith("__Host-ct_session=")]
    check(st == 200 and len(session) == 1, "đăng nhập đúng → 200 + cookie phiên")
    flags = session[0].lower()
    check(all(f in flags for f in ("httponly", "secure", "samesite=strict", "path=/")),
          "cookie HttpOnly + Secure + SameSite=Strict")

    st, s, _ = c.call("GET", "/api/status")
    check(st == 200 and isinstance(s, dict), "status sau đăng nhập → 200")
    check(s["binance_env"] == "TESTNET" and s["mode"] == "PAPER", "TESTNET + PAPER")
    check(s["safety"] == args.expect_safety, f"Safety = {args.expect_safety} (thấy {s['safety']})")
    check(s["allows_new_orders"] is (s["safety"] == "ACTIVE"), "lệnh mới khớp Safety")
    check(s["api_key_check"] in ("NOT_APPLICABLE", "RUNNING", "NOT_RUN"), "kiểm khóa TESTNET")
    check(isinstance(s.get("clock"), dict) and isinstance(s.get("disks"), list),
          "có đồng hồ + ổ đĩa")
    check(len(s["candle_sources"]) == 6, "có trạng thái 6 chuỗi nến")
    print(f"thông tin: đồng hồ Binance = {s['clock']['binance_state']}, "
          f"sao lưu = {s['backup']['state']}, "
          f"nến = {sorted({c['status'] for c in s['candle_sources']})}")

    if args.kill_switch:
        st, v, _ = c.call("POST", "/api/safety", {"action": "HALT"})
        check(st == 200 and v["state"] == "HALTED", "HALT → HALTED")
        st, _, _ = c.call("POST", "/api/safety", {"action": "RESUME"})
        check(st == 403, "mở lại từ HALTED không nhập lại mật khẩu → 403")
        st, _, _ = c.call("POST", "/api/auth/reauth", {"password": password})
        check(st == 200, "nhập lại mật khẩu → 200")
        st, v, _ = c.call("POST", "/api/safety", {"action": "RESUME"})
        check(st == 200 and v["state"] == "ACTIVE", "mở lại → ACTIVE")
        st, _, _ = c.call("POST", "/api/safety", {"action": "RESUME", "reauthenticated": True})
        check(st == 422, "body tự khai reauthenticated → 422")
        st, v, _ = c.call("POST", "/api/safety", {"action": "PAUSE"})
        check(st == 200 and v["state"] == "PAUSED", "PAUSE → PAUSED")

    st, _, _ = c.call("POST", "/api/auth/logout", {})
    check(st in (200, 204), "đăng xuất")
    st, _, _ = c.call("GET", "/api/status")
    check(st == 401, "sau đăng xuất → 401")
    print(f"E2E đạt ({urlsplit(args.base).netloc})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
