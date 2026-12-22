# Tiến độ dự án — Crypto Trading (Binance Futures)

> File này **ngắn** và được nạp tự động mỗi lượt (qua `CLAUDE.md`). Chỉ giữ trạng thái hiện tại. Chi tiết theo giai đoạn ở `docs/giai-doan/` — mỗi phiên chỉ mở **file của giai đoạn đang làm**.
> Kiến trúc tham khảo: bot vàng `../gold_trading` (commit `72b7dd2`, chỉ đọc). Ghi chú kỹ thuật: `docs/ghi-chu-ky-thuat.md` — chỉ đọc mục liên quan.

**Cập nhật lần cuối:** 2026-12-22 · **Nhánh làm việc:** `develop`

## Trạng thái hiện tại

- **GĐ0** — [`GD0-nen-mong.md`](docs/giai-doan/GD0-nen-mong.md): tài liệu xong (việc, 37 case, Gate, DEC-01..11). **Xong:** CORE-01..04, DB-01..04, SAF-01..03, MOD-01, MOD-02, SEC-01..03, SEC-05, BNG-01, BNG-02, OPS-01, OPS-02, OPS-04..08, DSH-01; một phần: SEC-04 (còn khóa MAINNET thật), OPS-03 (còn Tailscale thật). Tiếp: **Gate trên máy Windows** (checklist `deploy/README.md` mục 9) → người dùng xác nhận đóng GĐ0.
- **GĐ1** — [`GD1-du-lieu-vao.md`](docs/giai-doan/GD1-du-lieu-vao.md) (làm song song khi Gate GĐ0 chờ máy Windows, DEC-13). **Xong:** BNG-03, ING-01..10, ING-12, ING-13 (nến, giá sống, bộ lọc sàn, chênh lệch, funding, open interest, long/short, lịch kinh tế Mỹ, trạng thái nguồn), DSH-02; một phần: ING-11 (có tin Fed, sàn đang bảo trì, lịch gỡ cặp; thiếu thông báo bảo trì hẹn trước — cần khóa API, DEC-15). Tiếp: chạy ≥ 5 ngày trên máy thật (Gate).
- **GĐ2** — [`GD2-dieu-phoi-lan-nhanh.md`](docs/giai-doan/GD2-dieu-phoi-lan-nhanh.md) (song song, DEC-19). **Xong:** FAST-01..07 (cổng chặn mở lệnh mới: lịch tin, bảo trì, gỡ cặp, giá sống, chênh lệch, nến, giá chạy mạnh, funding, Fed ngoài lịch; nhật ký chặn), ORC-01..03 (nhật ký sự kiện, job, `ct-replay`), DSH-03. Còn: Gate trên máy thật.
- **GĐ3** — [`GD3-analyst.md`](docs/giai-doan/GD3-analyst.md) (song song, DEC-28; chỉ mô tả, không đụng cổng chặn hay lệnh). **Xong:** ANA-01, TEC-01..04 (phân tích kỹ thuật H1, có so với H4 / D1, chạy tự động mỗi khi nến 1 giờ đóng, lưu trong `job_log`), ANA-02 (thẻ ở trang Thị trường), REG-01 (có xu hướng / đi ngang / biến động cao; chỉ tả quá khứ, không dùng làm lý do vào lệnh). Tiếp: sự kiện, vị thế, tin tức.
- Repo: https://github.com/bmlh3107002/crypto-trading (push bằng tài khoản collaborator). CI: GitHub Actions (`backend` với TimescaleDB thật, `binance_gateway`, `frontend`, `docker` dựng cả hệ thống) — **kiểm sau mỗi push**.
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
| Dữ liệu phân tích | Nến công khai từ **sàn thật** (MAINNET), kể cả khi đặt lệnh ở TESTNET (DEC-12) |
| Chặn lệnh theo tin (GĐ2) | Tin mạnh 15/15 phút, tin vừa 5/10 phút; chưa rõ giờ → cả ngày; cặp có lịch gỡ, nguồn lịch chết, không rõ sàn bảo trì → chặn lệnh mới; có khóa API thì thêm kênh thông báo Binance; giá chạy ≥ 1,5 % (BTC) / 2 % (ETH) trong 15 phút → chặn tới khi yên 30 phút; funding ≥ 0,03 %/kỳ → chặn; Fed ra thông cáo ngoài lịch → 60 phút; chênh lệch ≥ 0,01 % → chặn tới khi yên 60 giây (DEC-16..27, [`01-chan-lenh-theo-tin.md`](docs/thiet-ke/01-chan-lenh-theo-tin.md)) |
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

Kết quả lần cuối (2026-12-22): backend 1468 passed (TimescaleDB thật + `CT_TEST_DOCKER=1`), binance_gateway 107 passed, frontend 110 passed + build đạt, ruff sạch.
