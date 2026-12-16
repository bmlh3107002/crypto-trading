# Tiến độ dự án — Crypto Trading (Binance Futures)

> File này **ngắn** và được nạp tự động mỗi lượt (qua `CLAUDE.md`). Chỉ giữ trạng thái hiện tại. Chi tiết theo giai đoạn ở `docs/giai-doan/` — mỗi phiên chỉ mở **file của giai đoạn đang làm**.
> Kiến trúc tham khảo: bot vàng `../gold_trading` (commit `72b7dd2`, chỉ đọc). Ghi chú kỹ thuật: `docs/ghi-chu-ky-thuat.md` — chỉ đọc mục liên quan.

**Cập nhật lần cuối:** 2026-12-16 · **Nhánh làm việc:** `develop`

## Trạng thái hiện tại

- **GĐ0** — [`GD0-nen-mong.md`](docs/giai-doan/GD0-nen-mong.md): tài liệu xong (việc, 33 case, Gate, DEC-01..11). **Xong:** CORE-01..04, DB-01..03, SAF-01..03, MOD-01, MOD-02, SEC-01..03, SEC-05, BNG-01, BNG-02, OPS-04; một phần: SEC-04 (còn khóa MAINNET thật), DSH-01 (còn ô đồng hồ / sao lưu / ổ đĩa), OPS-01 (Docker compose chạy thật; còn `backup`), OPS-03, OPS-06. Tiếp: OPS-06 (correlation_id) → OPS-07 đồng hồ → OPS-08 ổ đĩa → DB-04 → OPS-05 CI.
- Repo: https://github.com/bmlh3107002/crypto-trading (push bằng tài khoản collaborator). CI chưa có (OPS-05).
- Bản đồ giai đoạn, nguyên tắc, bất biến: [`docs/giai-doan/README.md`](docs/giai-doan/README.md).

## Quyết định đã chốt

| Chủ đề | Quyết định |
| --- | --- |
| Thị trường | Binance **Futures USDⓈ-M**, margin isolated (DEC-01) |
| Cặp / khung | BTCUSDT + ETHUSDT (DEC-02), khung chính H1 (DEC-03) |
| Đòn bẩy | Mặc định **x30**, chỉnh trên giao diện; Risk từ chối nếu giá thanh lý không xa hơn SL (DEC-04) |
| Rủi ro | **2 %/lệnh · lỗ ngày 5 % · tuần 10 %**, luật cứng; tính cả phí + trượt giá + funding (DEC-05) |
| Nơi chạy | Docker trên máy Windows, song song bot vàng: project `crypto-trading`, container `ct-*`, cổng `127.0.0.1:8090` (DEC-06) |
| Người dùng | Một người; **không Keycloak**, đăng nhập **một mật khẩu** (băm trong `.env`) + Tailscale (DEC-07) |
| Môi trường | Mặc định **TESTNET**; MAINNET + LIVE khóa mặc định (DEC-08) |
| Khóa API | Một khóa: đọc + Futures, không quyền rút, có giới hạn IP, tự kiểm lúc khởi động (DEC-09); tắt cả quyền chuyển nội bộ (DEC-11) |
| Ngôn ngữ / stack | Python + `uv`, FastAPI/Pydantic, SQLAlchemy 2 Core + psycopg 3, Alembic, TimescaleDB; React 18 + TS + Vite, i18next tiếng Việt, theme CutlotDesk, `lightweight-charts@4.2.1` |
| Cấu trúc | Monorepo: `backend/`, `binance_gateway/`, `frontend/`, `contracts/`, `ops/`, `deploy/` |
| Contract | Pydantic là nguồn sự thật → `contracts/openapi.json` → type TS |
| Git | Push `develop`. Không tạo PR nếu chưa được yêu cầu |
| Tiền tố | Package `crypto_trading`, biến môi trường `CT_` (DEC-10) |

## Lệnh kiểm tra nhanh

```bash
cd backend && uv sync && uv run pytest -q && uv run ruff check .
```

Test trên TimescaleDB thật (bắt buộc trước push nếu sửa DB): xem `docs/ghi-chu-ky-thuat.md` mục "Test DB".

```bash
cd binance_gateway && uv sync && uv run pytest -q && uv run ruff check .
```

```bash
cd frontend && npm install && npm run check && npm run build
```

Kết quả lần cuối (2026-12-16): backend 619 passed (có TimescaleDB thật), frontend 40 passed + build đạt, binance_gateway 54 passed, ruff sạch. `ct-gateway check` với TESTNET thật: đạt. `docker compose up -d --build` trên máy dev: 3 container healthy.
