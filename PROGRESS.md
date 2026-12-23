# Tiến độ dự án — Crypto Trading (Binance Futures)

> File này **ngắn** và được nạp tự động mỗi lượt (qua `CLAUDE.md`). Chỉ giữ trạng thái hiện tại. Chi tiết theo giai đoạn ở `docs/giai-doan/` — mỗi phiên chỉ mở **file của giai đoạn đang làm**.
> Kiến trúc tham khảo: bot vàng `../gold_trading` (commit `72b7dd2`, chỉ đọc). Ghi chú kỹ thuật: `docs/ghi-chu-ky-thuat.md` — chỉ đọc mục liên quan.

**Cập nhật lần cuối:** 2026-12-23 · **Nhánh làm việc:** `develop`

## Trạng thái hiện tại

- **GĐ0** — [`GD0-nen-mong.md`](docs/giai-doan/GD0-nen-mong.md): code xong; một phần: SEC-04 (còn khóa MAINNET thật), OPS-03 (còn Tailscale thật). Tiếp: **Gate trên máy Windows** (checklist `deploy/README.md` mục 9) → người dùng xác nhận đóng GĐ0.
- **GĐ1** — [`GD1-du-lieu-vao.md`](docs/giai-doan/GD1-du-lieu-vao.md) (song song, DEC-13): code xong; một phần: ING-11 (thiếu thông báo bảo trì hẹn trước — cần khóa API, DEC-15). Tiếp: chạy ≥ 5 ngày trên máy thật (Gate).
- **GĐ2** — [`GD2-dieu-phoi-lan-nhanh.md`](docs/giai-doan/GD2-dieu-phoi-lan-nhanh.md) (song song, DEC-19): code xong. Còn: Gate trên máy thật (`ct-replay`).
- **GĐ3** — [`GD3-analyst.md`](docs/giai-doan/GD3-analyst.md) (song song, DEC-28): code xong. Còn: Gate trên máy thật (≥ 3 ngày).
- **GĐ4** — [`GD4-nhan-dinh.md`](docs/giai-doan/GD4-nhan-dinh.md) (song song, DEC-30): gộp năm bản thành một nhận định mỗi cặp. **Không nêu hướng mua/bán** (DEC-31). Thiếu kỹ thuật, trạng thái hoặc sự kiện → không có nhận định → không có lệnh mới (DEC-32). Code xong. Còn: Gate trên máy thật (`ct-views`).
- **GĐ5** — [`GD5-ke-hoach-giao-dich.md`](docs/giai-doan/GD5-ke-hoach-giao-dich.md) (song song, DEC-33): **xong bước 1–4** (giá thanh lý, khối lượng, đòn bẩy; hồ sơ rủi ro; chiến lược v1; đề xuất lệnh). Chưa duyệt lệnh, chưa gửi lệnh nào. Còn bước 5–6 (sổ rủi ro, cổng duyệt).
- **GĐ6** — [`GD6-backtest.md`](docs/giai-doan/GD6-backtest.md) (mở sớm, DEC-45): `ct-backtest` xong; **chiến lược v1 KHÔNG ĐẠT** (538 lệnh, +0,069 R, khoảng −0,089…+0,228) → bỏ v1. [Kết quả](docs/thiet-ke/13-kiem-chien-luoc.md). Chưa có chiến lược nào dùng được; v2 thử thu funding hai chân, [luật bước 1](docs/thiet-ke/16-thu-funding-buoc-1.md) chờ người dùng duyệt (DEC-51, 52).
- **GĐ8** — [`GD8-chay-gia-lap.md`](docs/giai-doan/GD8-chay-gia-lap.md) (mở sớm riêng cảnh báo Telegram, DEC-46..50): thiết kế đã duyệt, đang viết code.
- Repo: https://github.com/bmlh3107002/crypto-trading (push bằng tài khoản collaborator). CI: GitHub Actions (`backend` với TimescaleDB thật, `binance_gateway`, `frontend`, `docker` dựng cả hệ thống) — **kiểm sau mỗi push**.
- Bản đồ giai đoạn, nguyên tắc, bất biến: [`docs/giai-doan/README.md`](docs/giai-doan/README.md).

## Quyết định đã chốt

| Chủ đề | Quyết định |
| --- | --- |
| Thị trường | Binance **Futures USDⓈ-M**, margin isolated (DEC-01) |
| Cặp / khung | BTCUSDT + ETHUSDT (DEC-02), khung chính H1 (DEC-03) |
| Đòn bẩy | Trần mặc định **x30**, chỉnh trên giao diện (DEC-04); SL rộng thì tự hạ đòn bẩy của lệnh (DEC-34) để giá thanh lý xa ≥ 1,5 lần khoảng SL (DEC-35); vị thế một chiều (DEC-37) |
| Rủi ro | **2 %/lệnh · lỗ ngày 5 % · tuần 10 %**, luật cứng; tính cả phí + trượt giá + funding (DEC-05); **hai cặp cộng lại ≤ 2 %** (DEC-36); mức phí, trượt giá: DEC-38 |
| Chiến lược v1 | `breakout-1` (phá vỡ 20 nến H4): **đã kiểm, không đạt, bỏ** (DEC-40..45). Không chỉnh số chạy lại trên cùng dữ liệu |
| Nơi chạy | Docker trên máy Windows, song song bot vàng: project `crypto-trading`, container `ct-*`, cổng `127.0.0.1:8090` (DEC-06) |
| Người dùng | Một người; **không Keycloak**, đăng nhập **một mật khẩu** (băm trong `.env`) + Tailscale (DEC-07) |
| Môi trường | Mặc định **TESTNET**; MAINNET + LIVE khóa mặc định (DEC-08) |
| Dữ liệu phân tích | Nến công khai từ **sàn thật** (MAINNET), kể cả khi đặt lệnh ở TESTNET (DEC-12) |
| Chặn lệnh theo tin (GĐ2) | Tin mạnh 15/15 phút, tin vừa 5/10; chưa rõ giờ → cả ngày; không biết → chặn; giá chạy mạnh, funding cao, chênh lệch giãn, Fed ngoài lịch → chặn. Số cụ thể: DEC-16..27 ([`01-chan-lenh-theo-tin.md`](docs/thiet-ke/01-chan-lenh-theo-tin.md)) |
| Telegram | Một chiều; tin nặng luôn có chuông, đêm 23–7 giờ các tin khác không chuông; tóm tắt 07:00; báo vào lệnh **tắt** tới khi có chiến lược đạt (DEC-46..50) |
| Khóa API | Một khóa: đọc + Futures, không quyền rút, có giới hạn IP, tự kiểm lúc khởi động (DEC-09); tắt cả quyền chuyển nội bộ (DEC-11) |
| Ngôn ngữ / stack | Python + `uv`, FastAPI/Pydantic, SQLAlchemy 2 Core + psycopg 3, Alembic, TimescaleDB; React 18 + TS + Vite, i18next tiếng Việt, theme CutlotDesk, `lightweight-charts@4.2.1` |
| Cấu trúc | Monorepo: `backend/`, `binance_gateway/`, `frontend/`, `contracts/`, `ops/`, `deploy/` |
| Tiền tố | Package `crypto_trading`, biến môi trường `CT_` (DEC-10) |

## Lệnh kiểm tra nhanh

`backend/` và `binance_gateway/`: `uv sync && uv run pytest -q && uv run ruff check .` · `frontend/`: `npm install && npm run check && npm run build`. Test trên TimescaleDB thật (bắt buộc trước push nếu sửa DB): `docs/ghi-chu-ky-thuat.md` mục "Test DB".

Kết quả lần cuối (2026-12-23): backend 2060 passed (TimescaleDB thật + `CT_TEST_DOCKER=1`), binance_gateway 107 passed, frontend 206 passed + build đạt, ruff sạch.
