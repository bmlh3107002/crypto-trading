# Tiến độ dự án — Crypto Trading (Binance Futures)

> File này **ngắn** và được nạp tự động mỗi lượt (qua `CLAUDE.md`). Chỉ giữ trạng thái hiện tại. Chi tiết theo giai đoạn ở `docs/giai-doan/` — mỗi phiên chỉ mở **file của giai đoạn đang làm**.
> Kiến trúc tham khảo: bot vàng `../gold_trading` (commit `72b7dd2`, chỉ đọc). Ghi chú kỹ thuật: `docs/ghi-chu-ky-thuat.md` — chỉ đọc mục liên quan.

**Cập nhật lần cuối:** 2026-12-29 · **Nhánh làm việc:** `develop`

## Trạng thái hiện tại

- **GĐ0** — [`GD0`](docs/giai-doan/GD0-nen-mong.md): code xong, chạy trên máy Windows từ 23/12. Còn Gate: chạy cùng bot vàng, 2 case một phần (0-C16, 0-C22) → người dùng xác nhận.
- **GĐ1** — [`GD1`](docs/giai-doan/GD1-du-lieu-vao.md) (DEC-13): code xong. Còn Gate 5 ngày, **đếm từ 22:23 ngày 24/12** (`67636f0`), sớm nhất đủ 22:23 ngày 29/12 (28/12 xem lại: app chưa khởi động lại lần nào); đủ thì chạy `ct-market verify` (`deploy/README.md` mục 8). Trong lúc đó không cập nhật máy Windows trừ lỗi nặng. Kênh thông báo Binance (ING-11): code xong, chỉ để đọc trên trang; cài cùng bản sau ngày 29/12.
- **GĐ2** [`GD2`](docs/giai-doan/GD2-dieu-phoi-lan-nhanh.md), **GĐ3** [`GD3`](docs/giai-doan/GD3-analyst.md), **GĐ4** [`GD4`](docs/giai-doan/GD4-nhan-dinh.md), **GĐ5** [`GD5`](docs/giai-doan/GD5-ke-hoach-giao-dich.md): code xong, còn Gate. Bot không nêu hướng mua/bán cho người dùng (DEC-31). Cổng duyệt chỉ duyệt cho bot **tiền giả** (DEC-80).
- **GĐ6** — [`GD6`](docs/giai-doan/GD6-backtest.md): bốn chiến lược đã kiểm, **cả bốn KHÔNG ĐẠT, đã bỏ** (thiết kế 13, 16, 21, 22). Đã dùng 4 / 5 lần thử; **dừng tìm, giữ lại lần thứ 5 (DEC-70).** Đã đo lại ngưỡng chặn theo tin (BTE-05, [01](docs/thiet-ke/01-chan-lenh-theo-tin.md)); còn DEC-27.
- **GĐ8** — [`GD8`](docs/giai-doan/GD8-chay-gia-lap.md) (mở sớm riêng Telegram): code xong, gửi từ máy Windows. App ở máy Mac đã tắt, không bật lại. App chết thì `ct-canh-app` nhắn; mất điện thì healthchecks.io nhắn. Báo tín hiệu vào lệnh đang tắt.
- **GĐ9** — [`GD9`](docs/giai-doan/GD9-testnet.md) (mở sớm phần Testnet, DEC-78..85, 88..92): bot tự đặt lệnh bằng **tiền giả** trên sàn demo, bước 1–5 code xong, chạy trên máy Windows từ 24/12. **100 lệnh tập đạt 29/12** (SL trên sàn chậm nhất 1,69 giây). Tiếp: bước 6, rút mạng và tắt máy khi đang giữ lệnh, một vòng ba tuần, mỗi tuần một luật ([32](docs/thiet-ke/32-thu-nhieu-chien-luoc-demo.md)). Phần luân phiên **code xong, chưa cài: chỉ cài sau 22:23 ngày 29/12** (DEC-92); vòng đầu từ 04/01/2027. **Không có đường gửi lệnh tiền thật**; thay khóa là chưa đủ.
- **Canh lệnh tự đánh** — [`CL`](docs/giai-doan/CL-canh-lenh.md) (DEC-71..77, 86, 87): cả 5 bước chạy trên máy Windows bằng khóa thật chỉ có quyền đọc.
  - Chạy từ 22:23 ngày 24/12: giao diện chung cho tiền thật và tiền giả, menu bốn mục ([31](docs/thiet-ke/31-giao-dien-chung.md)); năm số cho tiền thật, lệnh tự đánh không còn khóa 2 % / x30 ([23](docs/thiet-ke/23-kiem-lenh.md)).
  - Đồng hồ máy Windows hết trôi sau khi chỉnh lúc 22:35 ngày 24/12 (`deploy/README.md` mục 1); quá 1 giây thì bot ngừng đọc tài khoản.
  - Còn người dùng: đối chiếu SL, tổng ngày và tuần, vài lệnh với app Binance.
- Repo: https://github.com/bmlh3107002/crypto-trading (push bằng tài khoản collaborator). CI: GitHub Actions 5 job, có TimescaleDB thật và dựng cả hệ thống — **kiểm sau mỗi push**.
- Bản đồ giai đoạn, nguyên tắc, bất biến: [`docs/giai-doan/README.md`](docs/giai-doan/README.md).

## Quyết định đã chốt

| Chủ đề | Quyết định |
| --- | --- |
| Thị trường | Binance **Futures USDⓈ-M**, margin isolated (DEC-01) |
| Cặp / khung | BTCUSDT + ETHUSDT (DEC-02), khung chính H1 (DEC-03) |
| Đòn bẩy | Phần tự động trần **x30** (DEC-04); lệnh tự đánh và tiền giả: số người dùng nhập, tới x125 (DEC-81, 87); SL rộng thì tự hạ đòn bẩy của lệnh (DEC-34) để giá thanh lý xa ≥ 1,5 lần khoảng SL (DEC-35); vị thế một chiều (DEC-37) |
| Rủi ro | **Phần tự động tiền thật: 2 %/lệnh · hai cặp cộng lại ≤ 2 % · ngày 5 % · tuần 10 %, luật cứng** (DEC-05, 36, 58..63). **Lệnh tự đánh: năm số người dùng nhập, bot chỉ cảnh báo** (DEC-87). **Bot tiền giả: năm số riêng, bot tự dừng theo** (DEC-81). Tính cả phí, trượt giá, funding (DEC-38). Ngày mới 7 giờ sáng VN |
| Chiến lược v1 | `breakout-1` (phá vỡ 20 nến H4): **đã kiểm, không đạt, bỏ** (DEC-40..45). Không chỉnh số chạy lại trên cùng dữ liệu |
| Nơi chạy | Docker trên máy Windows, song song bot vàng: project `crypto-trading`, container `ct-*`, cổng `127.0.0.1:8090` (DEC-06) |
| Người dùng | Một người; **không Keycloak**, đăng nhập **một mật khẩu** (băm trong `.env`) + Tailscale (DEC-07) |
| Môi trường | Mặc định **TESTNET**; MAINNET + LIVE khóa mặc định (DEC-08) |
| Dữ liệu phân tích | Nến công khai từ **sàn thật** (MAINNET), kể cả khi đặt lệnh ở TESTNET (DEC-12) |
| Chặn lệnh theo tin (GĐ2) | Tin mạnh 15/15 phút, tin vừa 5/10, họp báo Fed 15/60; không biết → chặn. Số cụ thể: DEC-16..27, 53, 93 ([`01`](docs/thiet-ke/01-chan-lenh-theo-tin.md)) |
| Telegram | Một chiều; tin nặng luôn có chuông, đêm 23–7 giờ các tin khác không chuông; tóm tắt 07:00 (DEC-46..50, 55) |
| Khóa API | Không quyền rút, có giới hạn IP, tự kiểm lúc khởi động (DEC-09, 11). Khóa tiền thật chỉ để xem (DEC-74); khóa demo để bot tiền giả đặt lệnh (DEC-79) |
| Ngôn ngữ / stack | Python + `uv`, FastAPI/Pydantic, SQLAlchemy 2 Core + psycopg 3, Alembic, TimescaleDB; React 18 + TS + Vite, i18next tiếng Việt, theme CutlotDesk, `lightweight-charts@4.2.1` |
| Cấu trúc | Monorepo: `backend/`, `binance_gateway/`, `binance_orders/`, `frontend/`, `contracts/`, `ops/`, `deploy/` |
| Tiền tố | Package `crypto_trading`, biến môi trường `CT_` (DEC-10) |

## Lệnh kiểm tra nhanh

`backend/`, `binance_gateway/` và `binance_orders/`: `uv sync && uv run pytest -q && uv run ruff check .` · `frontend/`: `npm install && npm run check && npm run build`. Test trên TimescaleDB thật (bắt buộc trước push nếu sửa DB): `docs/ghi-chu-ky-thuat.md` mục "Test DB".

Kết quả lần cuối (2026-12-29): backend 3514 passed, 877 bỏ qua (cần TimescaleDB hoặc Docker, CI chạy), binance_gateway 249 passed, binance_orders 143 passed, frontend 480 passed + build đạt, ruff sạch.
